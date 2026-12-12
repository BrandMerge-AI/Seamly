from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

from sqlalchemy import JSON, Column, text
from sqlmodel import Field, Session, SQLModel, create_engine

from shared.schemas import EditTier, JobStatus

ROOT = Path(__file__).resolve().parents[1]
engine = create_engine(f"sqlite:///{ROOT / 'seamly.db'}", connect_args={"check_same_thread": False})


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SenderRole(str, Enum):
    PARTNER = "partner"
    BRAND = "brand"


class Project(SQLModel, table=True):
    __tablename__ = "projects"
    id: int | None = Field(default=None, primary_key=True)
    title: str
    brand_guidelines: str = ""
    created_at: datetime = Field(default_factory=_now)


class Message(SQLModel, table=True):
    __tablename__ = "messages"
    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="projects.id", index=True)
    sender_role: SenderRole
    content: str
    timestamp_ref: float | None = Field(default=None, description="Video time (s) the message refers to")
    created_at: datetime = Field(default_factory=_now)


class VideoVersion(SQLModel, table=True):
    __tablename__ = "video_versions"
    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="projects.id", index=True)
    version_num: int
    file_url: str = Field(description="Native-resolution video, served with HTTP Range support")
    proxy_url: str | None = Field(default=None, description="720p proxy; null until generated")
    is_approved: bool = False
    is_rejected: bool = False
    analysis: dict | None = Field(default=None, sa_column=Column(JSON),
                                  description="AnalysisReport from the AI worker")
    created_at: datetime = Field(default_factory=_now)


class EditJob(SQLModel, table=True):
    __tablename__ = "edit_jobs"
    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="projects.id", index=True)
    status: JobStatus = JobStatus.UPLOADING
    tier: EditTier | None = Field(default=None, description="null for upload/analysis jobs")
    prompt: str | None = None
    start_sec: float | None = None
    end_sec: float | None = None
    product_png_url: str | None = None
    output_version_id: int | None = Field(default=None, foreign_key="video_versions.id")
    error: str | None = None
    created_at: datetime = Field(default_factory=_now)


def init_db():
    SQLModel.metadata.create_all(engine)
    with engine.begin() as c:  # columns added after a table existed (create_all never alters tables)
        cols = {r[1] for r in c.execute(text("PRAGMA table_info(video_versions)"))}
        if "is_rejected" not in cols:
            c.execute(text("ALTER TABLE video_versions ADD COLUMN is_rejected BOOLEAN NOT NULL DEFAULT 0"))


def get_session():
    with Session(engine) as s:
        yield s
