"""Background jobs run via FastAPI BackgroundTasks. Heavy ffmpeg/OpenCV work goes to threads so
the API stays responsive while a 4K render runs."""
import asyncio
import shutil
import traceback
from pathlib import Path

from sqlmodel import Session, func, select

from ai_client import analyze
from proxy import make_proxy
from shared.schemas import BBox, EditTier, JobStatus
from slicer import extract_slice, probe, splice
from tier1_planar import render_tier1
from tier2_composite import run_tier2

from .db import ROOT, EditJob, Project, VideoVersion, engine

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


async def process_upload(job_id: int, version_id: int):
    """uploading -> (720p proxy) -> analyzing -> (AI /analyze) -> ready"""
    try:
        with Session(engine) as s:
            v = s.get(VideoVersion, version_id)
            guidelines = s.get(Project, v.project_id).brand_guidelines
            src = to_path(v.file_url)
        proxy = Path(src).with_name(Path(src).stem + "_proxy.mp4")
        await asyncio.to_thread(make_proxy, src, str(proxy))
        with Session(engine) as s:
            v = s.get(VideoVersion, version_id)
            v.proxy_url = to_url(proxy)
            s.add(v); s.commit()
        _set(job_id, status=JobStatus.ANALYZING)
        report = await analyze(str(proxy), guidelines)
        with Session(engine) as s:
            v = s.get(VideoVersion, version_id)
            v.analysis = report.model_dump(mode="json")
            s.add(v); s.commit()
        _set(job_id, status=JobStatus.READY)
    except Exception as e:
        _fail(job_id, e)


def _cleanup_workdir(wd: Path):
    """Remove bulky intermediate slices and PNG sequences, keeping lightweight JSON diagnostics."""
    for item in wd.iterdir():
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
        elif item.suffix.lower() != ".json":
            item.unlink(missing_ok=True)


async def process_edit(job_id: int, base_version_id: int, bbox: BBox | None, mask_mode: str = "auto"):
    """rendering -> slice -> tier1/tier2 -> splice -> new proxy -> new video_version -> ready"""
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

            native = await asyncio.to_thread(extract_slice, src, start, end, str(wd / "slice.mp4"))
            proxy_slice = await asyncio.to_thread(extract_slice, proxy, start, end, str(wd / "proxy_slice.mp4"))
            if tier == EditTier.INPAINT:
                pinfo = await asyncio.to_thread(probe, proxy)
                edited = await run_tier2(native, bbox, (pinfo["width"], pinfo["height"]), prompt, png,
                                         str(wd / "edited.mp4"), str(wd), proxy_slice=proxy_slice,
                                         mask_mode=mask_mode)
            else:
                edited = await render_tier1(native, proxy_slice, bbox, png, str(wd / "edited.mp4"), str(wd))
            await asyncio.to_thread(splice, src, edited, start, end, str(out))
            out_proxy = out.with_name(out.stem + "_proxy.mp4")
            await asyncio.to_thread(make_proxy, str(out), str(out_proxy))

        with Session(engine) as s:
            n = s.exec(select(func.max(VideoVersion.version_num)).where(VideoVersion.project_id == pid)).one()
            v = VideoVersion(project_id=pid, version_num=(n or 0) + 1, file_url=to_url(out),
                             proxy_url=to_url(out_proxy), analysis=analysis)  # same footage, same analysis
            s.add(v); s.commit(); s.refresh(v)
        _set(job_id, status=JobStatus.READY, output_version_id=v.id)
    except Exception as e:
        _fail(job_id, e)
    finally:
        if wd and wd.exists():
            await asyncio.to_thread(_cleanup_workdir, wd)
