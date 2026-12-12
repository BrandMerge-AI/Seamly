"""Seamly backend API. Run from repo root:  uvicorn app.main:app --port 8000   (docs: /docs)"""
import asyncio
import shutil
import sys
from contextlib import asynccontextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "video-engine")]  # "video-engine" isn't an importable name

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, UploadFile  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from sqlmodel import Session, SQLModel, func, select  # noqa: E402

from shared.schemas import VACE_FPS, VACE_FRAMES, BBox, EditTier, JobStatus  # noqa: E402
from slicer import probe  # noqa: E402

from .db import EditJob, Message, Project, SenderRole, VideoVersion, get_session, init_db  # noqa: E402
from .pipeline import STORAGE, process_edit, process_upload, project_dir, to_path, to_url  # noqa: E402

MAX_SECONDS = 40


@asynccontextmanager
async def lifespan(_):
    init_db()
    yield


STORAGE.mkdir(exist_ok=True)
app = FastAPI(title="Seamly API", lifespan=lifespan,
              description="Brand x creator collaboration on AI video edits. Poll `GET /jobs/{id}` for progress; "
                          "video files are served from `/storage/...` with HTTP Range support.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.mount("/storage", StaticFiles(directory=STORAGE), name="storage")


# ---- request / response bodies ----
class ProjectCreate(SQLModel):
    title: str
    brand_guidelines: str = ""


class MessageCreate(SQLModel):
    sender_role: SenderRole
    content: str
    timestamp_ref: float | None = None


class Approve(SQLModel):
    sender_role: SenderRole = SenderRole.BRAND


class ProjectDetail(SQLModel):
    project: Project
    messages: list[Message]
    versions: list[VideoVersion]
    active_jobs: list[EditJob]


def _project(s: Session, project_id: int) -> Project:
    if not (p := s.get(Project, project_id)):
        raise HTTPException(404, "project not found")
    return p


def _log(s: Session, project_id: int, role: SenderRole, content: str, t: float | None = None):
    s.add(Message(project_id=project_id, sender_role=role, content=content, timestamp_ref=t))


# ---- routes ----
@app.post("/projects", response_model=Project, tags=["projects"])
def create_project(body: ProjectCreate, s: Session = Depends(get_session)):
    p = Project.model_validate(body)
    s.add(p); s.commit(); s.refresh(p)
    return p


@app.get("/projects/{project_id}", response_model=ProjectDetail, tags=["projects"])
def get_project(project_id: int, s: Session = Depends(get_session)):
    p = _project(s, project_id)
    where = lambda m: m.project_id == project_id  # noqa: E731
    return ProjectDetail(
        project=p,
        messages=s.exec(select(Message).where(where(Message)).order_by(Message.id)).all(),
        versions=s.exec(select(VideoVersion).where(where(VideoVersion)).order_by(VideoVersion.version_num)).all(),
        active_jobs=s.exec(select(EditJob).where(where(EditJob), EditJob.status.not_in(
            [JobStatus.READY, JobStatus.FAILED])).order_by(EditJob.id)).all())


@app.post("/projects/{project_id}/upload", response_model=EditJob, status_code=202, tags=["videos"],
          summary="Upload the partner's source video (<=40s, up to 4K); returns a job to poll")
async def upload(project_id: int, bg: BackgroundTasks, video: UploadFile = File(...),
                 sender_role: SenderRole = Form(SenderRole.PARTNER), s: Session = Depends(get_session)):
    _project(s, project_id)
    n = (s.exec(select(func.max(VideoVersion.version_num)).where(VideoVersion.project_id == project_id)).one() or 0) + 1
    dest = project_dir(project_id) / f"v{n}_source.mp4"
    with dest.open("wb") as f:
        await asyncio.to_thread(shutil.copyfileobj, video.file, f, 1 << 20)
    try:
        info = await asyncio.to_thread(probe, str(dest))
    except Exception:
        dest.unlink()
        raise HTTPException(422, "not a readable video file")
    if info["duration"] > MAX_SECONDS + 0.5:
        dest.unlink()
        raise HTTPException(422, f"video is {info['duration']:.1f}s; max is {MAX_SECONDS}s")

    v = VideoVersion(project_id=project_id, version_num=n, file_url=to_url(dest))
    s.add(v); s.commit(); s.refresh(v)
    job = EditJob(project_id=project_id, status=JobStatus.UPLOADING, output_version_id=v.id)
    _log(s, project_id, sender_role, f"Uploaded video v{n} ({info['width']}x{info['height']}, {info['duration']:.1f}s)")
    s.add(job); s.commit(); s.refresh(job)
    bg.add_task(process_upload, job.id, v.id)
    return job


@app.post("/projects/{project_id}/messages", response_model=Message, tags=["chat"])
def post_message(project_id: int, body: MessageCreate, s: Session = Depends(get_session)):
    _project(s, project_id)
    m = Message(project_id=project_id, **body.model_dump())
    s.add(m); s.commit(); s.refresh(m)
    return m


@app.post("/projects/{project_id}/edits", response_model=EditJob, status_code=202, tags=["edits"],
          summary="Request an edit on the latest version; returns a job to poll",
          description="bbox_* are in 720p-proxy pixels. If omitted, the AI analysis segment overlapping "
                      "[start_sec, end_sec] is used. tier2_inpaint spans at most 5.06s (81 frames @16fps).")
async def create_edit(project_id: int, bg: BackgroundTasks,
                      start_sec: float = Form(..., ge=0), end_sec: float = Form(..., gt=0),
                      prompt: str = Form(...), tier: EditTier = Form(...),
                      product: UploadFile = File(..., description="Brand product/logo PNG (alpha respected)"),
                      sender_role: SenderRole = Form(SenderRole.BRAND),
                      bbox_x: int | None = Form(None), bbox_y: int | None = Form(None),
                      bbox_w: int | None = Form(None, gt=0), bbox_h: int | None = Form(None, gt=0),
                      s: Session = Depends(get_session)):
    _project(s, project_id)
    base = s.exec(select(VideoVersion).where(VideoVersion.project_id == project_id)
                  .order_by(VideoVersion.version_num.desc())).first()
    if not base or not base.proxy_url:
        raise HTTPException(409, "upload a video and wait for its job to be ready first")
    if end_sec <= start_sec:
        raise HTTPException(422, "end_sec must be after start_sec")
    duration = (await asyncio.to_thread(probe, to_path(base.file_url)))["duration"]
    if end_sec > duration + 1e-3:
        raise HTTPException(422, f"end_sec is past the end of the video ({duration:.2f}s)")
    if tier == EditTier.INPAINT and end_sec - start_sec > VACE_FRAMES / VACE_FPS:
        raise HTTPException(422, f"tier2_inpaint edits span at most {VACE_FRAMES / VACE_FPS:.2f}s")

    if None not in (bbox_x, bbox_y, bbox_w, bbox_h):
        bbox = BBox(x=bbox_x, y=bbox_y, w=bbox_w, h=bbox_h)
    else:
        segs = (base.analysis or {}).get("segments", [])
        seg = next((g for g in segs if g["start_sec"] < end_sec and g["end_sec"] > start_sec), None)
        if not seg:
            raise HTTPException(422, "no bbox given and no analysis segment overlaps this time range")
        bbox = BBox(**seg["bbox"])

    data = await product.read()
    if cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED) is None:
        raise HTTPException(422, "product must be an image (PNG)")

    job = EditJob(project_id=project_id, status=JobStatus.RENDERING, tier=tier, prompt=prompt,
                  start_sec=start_sec, end_sec=end_sec)
    s.add(job); s.commit(); s.refresh(job)
    png = project_dir(project_id) / f"product_job{job.id}.png"
    png.write_bytes(data)
    job.product_png_url = to_url(png)
    _log(s, project_id, sender_role, f"Requested {tier.value} edit {start_sec:.2f}-{end_sec:.2f}s: {prompt}", start_sec)
    s.add(job); s.commit(); s.refresh(job)
    bg.add_task(process_edit, job.id, base.id, bbox)
    return job


@app.get("/jobs/{job_id}", response_model=EditJob, tags=["edits"],
         summary="Poll: uploading -> analyzing -> ready (uploads); rendering -> ready (edits); or failed")
def get_job(job_id: int, s: Session = Depends(get_session)):
    if not (job := s.get(EditJob, job_id)):
        raise HTTPException(404, "job not found")
    return job


@app.post("/versions/{version_id}/approve", response_model=VideoVersion, tags=["videos"],
          summary="Mark a version approved (un-approves the project's other versions)")
def approve(version_id: int, body: Approve, s: Session = Depends(get_session)):
    if not (v := s.get(VideoVersion, version_id)):
        raise HTTPException(404, "version not found")
    for other in s.exec(select(VideoVersion).where(VideoVersion.project_id == v.project_id)).all():
        other.is_approved = other.id == v.id
        s.add(other)
    _log(s, v.project_id, body.sender_role, f"Approved v{v.version_num}")
    s.commit(); s.refresh(v)
    return v
