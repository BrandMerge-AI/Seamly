import os
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

from sqlalchemy import JSON, Column, text
from sqlmodel import Field, Session, SQLModel, create_engine

from shared.schemas import EditTier, JobStatus

ROOT = Path(__file__).resolve().parents[1]
engine = create_engine(f"sqlite:///{os.environ.get('SEAMLY_DB') or ROOT / 'seamly.db'}",  # SEAMLY_DB: tests
                       connect_args={"check_same_thread": False})


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SenderRole(str, Enum):
    PARTNER = "partner"
    BRAND = "brand"


class SocialPlatform(str, Enum):
    INSTAGRAM = "instagram"
    FACEBOOK = "facebook"
    TIKTOK = "tiktok"
    YOUTUBE = "youtube"


class CampaignStatus(str, Enum):
    OPEN = "open"
    CLOSED = "closed"


class ProposalStatus(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"


class User(SQLModel, table=True):
    __tablename__ = "users"
    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(unique=True, index=True)
    password_hash: str
    role: SenderRole = Field(index=True)
    display_name: str
    handle_or_company: str = ""
    avatar_url: str = ""
    bio: str = ""
    website: str = ""
    created_at: datetime = Field(default_factory=_now)
    # End-to-end chat encryption (web/src/lib/e2e.ts): ECDH P-256 public key, and the private key encrypted in the
    # browser with a key derived from the password. The server never sees the password or the private key.
    public_key: str = ""
    encrypted_private_key: str = ""


class UserPublic(SQLModel):
    """Safe public user representation: no password hash, no private key, email only for the account owner."""
    id: int
    email: str = Field(default="", description="empty unless it is your own account")
    role: SenderRole
    display_name: str
    handle_or_company: str
    avatar_url: str
    bio: str
    website: str
    unclaimed: bool = Field(default=False, description="imported profile nobody has claimed yet")
    public_key: str = ""
    created_at: datetime


class BrandProfile(SQLModel, table=True):
    """Company / Brand profile (1-to-1 extension for role='brand' users, symmetrical to PartnerProfile)."""
    __tablename__ = "brand_profiles"
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", unique=True, index=True)
    company_name: str = ""
    industry: str = "General"
    headquarters: str = ""
    company_size: str = "11-50"
    default_brand_guidelines: str = ""
    typical_budget_usd: int = 1000
    target_niches: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    preferred_platforms: list[str] = Field(default_factory=lambda: ["instagram", "tiktok", "youtube"], sa_column=Column(JSON))
    brand_logo_png_url: str | None = None
    social_links: dict = Field(default_factory=dict, sa_column=Column(JSON))
    is_verified: bool = False
    updated_at: datetime = Field(default_factory=_now)


class PartnerProfile(SQLModel, table=True):
    __tablename__ = "partner_profiles"
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", unique=True, index=True)
    niche: str = "General"
    location: str = ""
    languages: list[str] = Field(default_factory=lambda: ["en"], sa_column=Column(JSON))
    categories: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    rate_per_video_usd: int = 500
    total_followers: int = 0
    avg_views: int = 0
    avg_engagement_rate: float = 0.0
    completed_deals: int = 0
    rating: float = 5.0
    is_verified: bool = False
    # creator_import: niche tags, regular advertisers, estimated audience age, how the creator was found
    insights: dict = Field(default_factory=dict, sa_column=Column(JSON))
    updated_at: datetime = Field(default_factory=_now)


class SocialAccount(SQLModel, table=True):
    __tablename__ = "social_accounts"
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    platform: SocialPlatform = Field(index=True)
    handle: str
    profile_url: str = ""
    followers: int = 0
    following: int = 0
    posts_count: int = 0
    avg_views: int = 0
    avg_likes: int = 0
    avg_comments: int = 0
    engagement_rate: float = Field(default=0.0, description="Engagement percentage (e.g. 4.8 = 4.8%)")
    growth_30d_pct: float = 0.0
    audience_demographics: dict = Field(default_factory=dict, sa_column=Column(JSON))
    source: str = Field(default="estimated", description="youtube_api | meta_graph | rapidapi | estimated")
    last_synced_at: datetime = Field(default_factory=_now)


class Campaign(SQLModel, table=True):
    __tablename__ = "campaigns"
    id: int | None = Field(default=None, primary_key=True)
    brand_id: int = Field(foreign_key="users.id", index=True)
    title: str
    description: str = ""
    brand_guidelines: str = ""
    niche: str = "General"
    budget_usd: int = 1000
    min_followers: int = 10000
    target_platforms: list[str] = Field(default_factory=lambda: ["instagram", "tiktok"], sa_column=Column(JSON))
    product_name: str = ""
    product_png_url: str | None = None
    placement_mode: str = Field(default="surface_object",
                                description="surface_object | flat_signage | apparel_logo | background_store")
    product_real_height_cm: float | None = Field(default=None, description="Real product height, for scale")
    status: CampaignStatus = CampaignStatus.OPEN
    created_at: datetime = Field(default_factory=_now)


class Project(SQLModel, table=True):
    __tablename__ = "projects"
    id: int | None = Field(default=None, primary_key=True)
    title: str
    brand_guidelines: str = ""
    brand_id: int | None = Field(default=None, foreign_key="users.id", index=True)
    partner_id: int | None = Field(default=None, foreign_key="users.id", index=True)
    campaign_id: int | None = Field(default=None, foreign_key="campaigns.id", index=True)
    created_at: datetime = Field(default_factory=_now)
    # Chat (api/chat_routes.py): the sponsor's Studio brief and how far each side has read
    brief: dict = Field(default_factory=dict, sa_column=Column(JSON),
                        description="{requirements, product, placement, assets: [{url, name}], video: {url, name}}")
    brand_read_id: int = 0
    partner_read_id: int = 0


class CollaborationProposal(SQLModel, table=True):
    __tablename__ = "proposals"
    id: int | None = Field(default=None, primary_key=True)
    campaign_id: int | None = Field(default=None, foreign_key="campaigns.id", index=True)
    brand_id: int = Field(foreign_key="users.id", index=True)
    partner_id: int = Field(foreign_key="users.id", index=True)
    initiated_by: SenderRole
    pitch: str = ""
    proposed_rate_usd: int = 500
    status: ProposalStatus = ProposalStatus.PENDING
    project_id: int | None = Field(default=None, foreign_key="projects.id")
    created_at: datetime = Field(default_factory=_now)


class Message(SQLModel, table=True):
    __tablename__ = "messages"
    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(foreign_key="projects.id", index=True)
    sender_role: SenderRole
    sender_user_id: int | None = Field(default=None, foreign_key="users.id")
    content: str
    timestamp_ref: float | None = Field(default=None, description="Video time (s) the message refers to")
    kind: str = Field(default="text", description="text | brief | asset (sponsor photo) | video (creator upload)")
    attachment_url: str | None = None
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
    driver_used: str | None = Field(default=None, description="Heavy node generator that really ran "
                                    "('preview_compositor' = no Wan); 'local_tier1' for tier1_planar")
    qa: dict | None = Field(default=None, sa_column=Column(JSON), description="FinalQAReport from the heavy node")
    error: str | None = None
    created_at: datetime = Field(default_factory=_now)


def _ensure_columns(conn, table: str, additions: dict[str, str]):
    cols = {r[1] for r in conn.execute(text(f"PRAGMA table_info({table})"))}
    for col, ddl in additions.items():
        if col not in cols:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}"))


def init_db():
    SQLModel.metadata.create_all(engine)
    with engine.begin() as c:  # columns added after a table existed (create_all never alters tables)
        _ensure_columns(c, "video_versions", {"is_rejected": "BOOLEAN NOT NULL DEFAULT 0"})
        _ensure_columns(c, "projects", {
            "brand_id": "INTEGER REFERENCES users(id)",
            "partner_id": "INTEGER REFERENCES users(id)",
            "campaign_id": "INTEGER REFERENCES campaigns(id)",
            "brief": "JSON", "brand_read_id": "INTEGER NOT NULL DEFAULT 0", "partner_read_id": "INTEGER NOT NULL DEFAULT 0",
        })
        _ensure_columns(c, "messages", {"sender_user_id": "INTEGER REFERENCES users(id)",
                                        "kind": "VARCHAR NOT NULL DEFAULT 'text'", "attachment_url": "VARCHAR"})
        _ensure_columns(c, "campaigns", {"placement_mode": "VARCHAR NOT NULL DEFAULT 'surface_object'",
                                         "product_real_height_cm": "FLOAT"})
        _ensure_columns(c, "edit_jobs", {"driver_used": "VARCHAR", "qa": "JSON"})
        _ensure_columns(c, "partner_profiles", {"insights": "JSON"})
        _ensure_columns(c, "users", {"public_key": "VARCHAR NOT NULL DEFAULT ''",
                                     "encrypted_private_key": "VARCHAR NOT NULL DEFAULT ''"})


def get_session():
    with Session(engine) as s:
        yield s
