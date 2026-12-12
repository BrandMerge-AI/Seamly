"""Shared contract between /app, /video-engine and the AI worker (real or mock)."""
from enum import Enum

from pydantic import BaseModel, Field

# Wan 2.1 VACE 1.3B input format: every /inpaint patch must match this exactly.
VACE_W, VACE_H, VACE_FPS, VACE_FRAMES = 832, 480, 16, 81


class EditTier(str, Enum):
    PLANAR = "tier1_planar"    # flat surface: logo/screen warp, no AI
    INPAINT = "tier2_inpaint"  # object edit via VACE crop-and-composite


class JobStatus(str, Enum):
    UPLOADING = "uploading"
    ANALYZING = "analyzing"
    RENDERING = "rendering"
    READY = "ready"
    FAILED = "failed"


class BBox(BaseModel):
    """Pixel box in 720p-proxy coordinates."""
    x: int
    y: int
    w: int = Field(gt=0)
    h: int = Field(gt=0)


class Segment(BaseModel):
    start_sec: float = Field(ge=0)
    end_sec: float = Field(gt=0)
    label: str
    bbox: BBox
    suggested_tier: EditTier
    confidence: float = Field(ge=0, le=1)


class AnalysisReport(BaseModel):
    compliant: bool
    issues: list[str] = []
    segments: list[Segment] = []
    proxy_width: int
    proxy_height: int
    duration_sec: float


class EditRequest(BaseModel):
    video_id: str
    start_sec: float = Field(ge=0)
    end_sec: float = Field(gt=0)
    prompt: str
    tier: EditTier
    bbox: BBox
    product_png: str | None = None  # stored filename of the uploaded product image


class InpaintResponse(BaseModel):
    width: int
    height: int
    fps: int
    num_frames: int
    prompt: str
    elapsed_sec: float
    video_b64: str  # mp4 bytes, base64
