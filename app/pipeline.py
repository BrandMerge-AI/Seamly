"""Background jobs run via FastAPI BackgroundTasks. Heavy ffmpeg/OpenCV work goes to threads so
the API stays responsive while a 4K render runs."""
import asyncio
import shutil
import traceback
from pathlib import Path

from sqlmodel import Session, func, select

from ai_client import b64, final_qa, plan_and_comply
from planner import PIPELINE_FOR_MODE, build_plan_request, plan_to_analysis
from proxy import make_proxy
from shared.schemas import AudienceContext, BBox, EditTier, JobStatus, SponsorAsset
from slicer import FFMPEG, extract_slice, probe, run, splice
from tier1_planar import render_tier1
from tier2_composite import run_tier2_range
from tier3_object import render_tier3

from .db import (ROOT, Campaign, EditJob, PartnerProfile, Project, SocialAccount, User, VideoVersion,
                 engine)

STORAGE = ROOT / "storage"
# shortcut: one 4K render at a time (RAM + NVENC + future GPU stages); queued jobs show "rendering"
RENDER_LOCK = asyncio.Lock()


def to_url(path: Path) -> str:
    return "/storage/" + path.relative_to(STORAGE).as_posix()


def to_path(url: str) -> str:
    return str(STORAGE / url.removeprefix("/storage/"))


def project_dir(project_id: int) -> Path:
    d = STORAGE / "projects" / str(project_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _set(job_id: int, **fields):
    with Session(engine) as s:
        job = s.get(EditJob, job_id)
        for k, v in fields.items():
            setattr(job, k, v)
        s.add(job)
        s.commit()


def _fail(job_id: int, e: Exception):
    traceback.print_exc()
    _set(job_id, status=JobStatus.FAILED, error=f"{type(e).__name__}: {e}"[:2000])


def sponsor_and_audience(s: Session, project: Project) -> tuple[SponsorAsset, AudienceContext, str | None]:
    """docs/PIPELINE.md §6: Campaign + brand -> SponsorAsset; the partner's social audience -> AudienceContext.
    Also returns the campaign's product PNG path (None if it has none on this machine)."""
    camp = s.get(Campaign, project.campaign_id) if project.campaign_id else None
    brand = s.get(User, project.brand_id) if project.brand_id else None
    mode = camp.placement_mode if camp else "surface_object"
    sponsor = SponsorAsset(
        sponsor_id=f"campaign-{camp.id}" if camp else f"project-{project.id}",
        brand_name=(brand.handle_or_company or brand.display_name) if brand else "Brand",
        campaign_title=camp.title if camp else project.title, category="custom", placement_mode=mode,
        prefer_pipeline=PIPELINE_FOR_MODE.get(mode, "wan21_vace_3d"),
        default_prompt=(f"{camp.product_name}: {camp.description}".strip(": ") if camp else "") or "the brand's product",
        grounding_target_hint="", real_height_cm=camp.product_real_height_cm if camp else None,
        brand_guidelines=project.brand_guidelines or (camp.brand_guidelines if camp else ""))

    prof, female, male, ages, total = None, 0.0, 0.0, {}, 0.0
    if project.partner_id:
        prof = s.exec(select(PartnerProfile).where(PartnerProfile.user_id == project.partner_id)).first()
        for a in s.exec(select(SocialAccount).where(SocialAccount.user_id == project.partner_id)):
            demo, w = a.audience_demographics or {}, float(max(a.followers, 1))  # follower-weighted
            if g := demo.get("gender_split"):
                female += w * g.get("female", 0) / 100; male += w * g.get("male", 0) / 100; total += w
            for k, pct in (demo.get("age_brackets") or {}).items():
                ages[k] = ages.get(k, 0) + w * pct
    audience = AudienceContext(
        location_city=prof.location if prof else "",
        female_ratio=round(female / total, 3) if total else 0.5, male_ratio=round(male / total, 3) if total else 0.5,
        age_bracket=max(ages, key=ages.get) if ages else "18-30",
        interests=[n for n in ((prof.niche if prof else None), (camp.niche if camp else None)) if n and n != "General"])

    png = camp.product_png_url if camp else None
    png = to_path(png) if png and png.startswith("/storage/") else None
    return sponsor, audience, png


async def process_upload(job_id: int, version_id: int):
    """uploading -> (720p proxy) -> analyzing -> (scene analysis here, plan + compliance on the heavy node) -> ready"""
    wd: Path | None = None
    try:
        with Session(engine) as s:
            v = s.get(VideoVersion, version_id)
            src = to_path(v.file_url)
            sponsor, audience, product = sponsor_and_audience(s, s.get(Project, v.project_id))
        proxy = Path(src).with_name(Path(src).stem + "_proxy.mp4")
        await asyncio.to_thread(make_proxy, src, str(proxy))
        with Session(engine) as s:
            v = s.get(VideoVersion, version_id)
            v.proxy_url = to_url(proxy)
            s.add(v); s.commit()
        _set(job_id, status=JobStatus.ANALYZING)
        wd = Path(src).parent / f"analysis{job_id}"
        body = await asyncio.to_thread(build_plan_request, str(proxy), wd, str(job_id), sponsor, audience, product)
        plan = await plan_and_comply(body)
        pinfo = await asyncio.to_thread(probe, str(proxy))
        with Session(engine) as s:
            v = s.get(VideoVersion, version_id)
            v.analysis = plan_to_analysis(plan, pinfo["width"], pinfo["height"], pinfo["duration"])
            s.add(v); s.commit()
        _set(job_id, status=JobStatus.READY)
    except Exception as e:
        _fail(job_id, e)
    finally:  # keep storyboard.jpg + key_frame.jpg (what the planner saw); drop thumbnails/candidates
        for d in (wd.iterdir() if wd and wd.exists() else []):
            if d.is_dir():
                shutil.rmtree(d, ignore_errors=True)


def _cleanup_workdir(wd: Path):
    """Remove bulky intermediate slices and PNG sequences, keeping lightweight JSON diagnostics."""
    for item in wd.iterdir():
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
        elif item.suffix.lower() != ".json":
            item.unlink(missing_ok=True)


async def process_edit(job_id: int, base_version_id: int, bbox: BBox | None, mask_mode: str = "auto",
                       explicit_bbox: bool = False, use_lathe: bool = False):
    """rendering -> slice -> tier1/tier2/tier3 -> splice -> new proxy -> new video_version -> ready"""
    wd: Path | None = None
    try:
        with Session(engine) as s:
            job = s.get(EditJob, job_id)
            tier, start, end, prompt = job.tier, job.start_sec, job.end_sec, job.prompt
            png, pid = to_path(job.product_png_url), job.project_id
        wd = project_dir(pid) / f"job{job_id}"
        wd.mkdir(exist_ok=True)
        out = project_dir(pid) / f"edit{job_id}.mp4"

        async with RENDER_LOCK:
            # Resolve latest ready version under RENDER_LOCK so queued edits chain sequentially
            with Session(engine) as s:
                base = (s.exec(select(VideoVersion)
                               .where(VideoVersion.project_id == pid, VideoVersion.proxy_url.is_not(None))
                               .order_by(VideoVersion.version_num.desc())).first()
                        or s.get(VideoVersion, base_version_id))
                src, proxy, analysis = to_path(base.file_url), to_path(base.proxy_url), base.analysis

            plan = (analysis or {}).get("plan") or {}
            if tier == EditTier.INPAINT:  # any length: consecutive /v1/vace/inpaint-sized chunks
                edited, driver = await run_tier2_range(src, proxy, start, end, bbox, prompt, png, str(wd), mask_mode,
                                                       job_id=str(job_id),
                                                       negative_prompt=plan.get("vace_negative_prompt", ""))
            elif tier == EditTier.OBJECT:
                native = await asyncio.to_thread(extract_slice, src, start, end, str(wd / "slice.mp4"))
                proxy_slice = await asyncio.to_thread(extract_slice, proxy, start, end, str(wd / "proxy_slice.mp4"))
                sp = None if explicit_bbox else plan.get("surface_placement")
                if sp and not (start - 0.5 <= float(sp.get("key_frame_time_sec", start)) <= end + 0.5):
                    sp = None
                edited, driver = await render_tier3(
                    native, proxy_slice, bbox, png, str(wd / "edited.mp4"), str(wd),
                    surface_placement=sp, slice_start_sec=start, use_lathe=use_lathe,
                )
            else:
                native = await asyncio.to_thread(extract_slice, src, start, end, str(wd / "slice.mp4"))
                proxy_slice = await asyncio.to_thread(extract_slice, proxy, start, end, str(wd / "proxy_slice.mp4"))
                edited = await render_tier1(native, proxy_slice, bbox, png, str(wd / "edited.mp4"), str(wd))
                driver = "local_tier1"
            _set(job_id, driver_used=driver)
            await asyncio.to_thread(splice, src, edited, start, end, str(out))
            out_proxy = out.with_name(out.stem + "_proxy.mp4")
            await asyncio.to_thread(make_proxy, str(out), str(out_proxy))

        with Session(engine) as s:
            n = s.exec(select(func.max(VideoVersion.version_num)).where(VideoVersion.project_id == pid)).one()
            v = VideoVersion(project_id=pid, version_num=(n or 0) + 1, file_url=to_url(out),
                             proxy_url=to_url(out_proxy), analysis=analysis)  # same footage, same analysis
            s.add(v); s.commit(); s.refresh(v)
        # Stage G: QA on the middle of the edited span. Never blocks delivery; the brand's approve/reject decides.
        qa_jpg = wd / "qa_frame.jpg"
        await asyncio.to_thread(run, [FFMPEG, "-y", "-v", "error", "-ss", f"{(start + end) / 2:.3f}", "-i", str(out),
                                      "-frames:v", "1", "-vf", "scale='min(1280,iw)':-2", str(qa_jpg)])
        qa = await final_qa({"job_id": str(job_id), "brand_name": plan.get("brand_name", "Brand"),
                             "placement_category": plan.get("placement_category", "surface_object"),
                             "vace_prompt": prompt, "driver_used": driver, "sample_frame_jpg_b64": b64(qa_jpg)})
        _set(job_id, status=JobStatus.READY, output_version_id=v.id, qa=qa)
    except Exception as e:
        _fail(job_id, e)
    finally:
        if wd and wd.exists():
            await asyncio.to_thread(_cleanup_workdir, wd)
