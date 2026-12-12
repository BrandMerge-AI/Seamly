"""Shared contract between /app, /video-engine and the heavy node (radu_heavy_node_16gb_vram/server.py).

Wire contract (JSON, binaries base64): docs/PIPELINE.md §4. The gateway's client is video-engine/ai_client.py.
- POST /v1/plan_and_comply -> EditPlanJSON (mask_bbox_norm [x1,y1,x2,y2] 0..1 of the 720p-proxy key frame)
- POST /v1/vace/inpaint    -> the same 832x480 @16fps clip, same frame count, edited where the mask is white
- POST /v1/final_qa        -> FinalQAReport
The gateway maps EditPlanJSON onto AnalysisReport (proxy-pixel BBox) for the frontend (video-engine/planner.py).
"""
import dataclasses
import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

try:  # the AI worker may import this file without python-dotenv installed
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
except ImportError:
    pass

# Wan 2.1 VACE input format: every /v1/vace/inpaint call must match this exactly. VACE_FRAMES is the length of
# one call and must be 4n+1 (Wan): 81 = 5s, 241 = 15s. Both servers must use the same value.
VACE_W, VACE_H, VACE_FPS = 832, 480, 16
VACE_FRAMES = int(os.environ.get("VACE_FRAMES", "81"))
if VACE_FRAMES % 4 != 1 or VACE_FRAMES < 5:
    raise ValueError(f"VACE_FRAMES={VACE_FRAMES} must be 4n+1 (81 = 5s, 241 = 15s)")


class EditTier(str, Enum):
    PLANAR = "tier1_planar"    # flat surface: logo/screen warp, no AI
    INPAINT = "tier2_inpaint"  # generative object/storefront edit via VACE crop-and-composite
    OBJECT = "tier3_object"    # tracked surface product placement (exact brand label, shadow & occlusion)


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


# --- Heavy-node wire objects (from BrandMerge-AI/Seamly, Radu). JSON bodies of /v1/plan_and_comply,
# /v1/final_qa. See docs/PIPELINE.md §4.

@dataclass
class AudienceContext:
    """
    Location, festival stage, and audience demographic signals used to dynamically
    match or customize sponsors for the same pre-filmed creator/event video.
    """
    event_or_venue: str = ""            # e.g. "Untold Festival - Main Stage", "Creator Tech Podcast"
    location_city: str = ""             # e.g. "Cluj-Napoca", "Bucharest", "London"
    female_ratio: float = 0.50          # 0.0 .. 1.0 (e.g. 0.78 = female-dominant stage)
    male_ratio: float = 0.50            # 0.0 .. 1.0 (e.g. 0.80 = male-dominant stage)
    age_bracket: str = "18-30"
    interests: List[str] = field(default_factory=list)  # e.g. ["beauty", "fashion", "pop"] or ["gaming", "esports"]
    time_of_day: str = "evening"

    def dominant_segment(self) -> str:
        if self.female_ratio >= 0.62:
            return "female_dominant"
        if self.male_ratio >= 0.62:
            return "male_dominant"
        return "balanced_general"


@dataclass
class SponsorAsset:
    sponsor_id: str
    brand_name: str
    campaign_title: str
    category: str                       # "beauty_fashion", "gaming_tech", "beverage", "apparel", "custom"
    placement_mode: str                 # "background_store", "surface_object", "apparel_logo", "flat_signage"
    prefer_pipeline: str                # "wan21_vace_3d" or "cotracker_2d_fast"
    default_prompt: str                 # Detailed visual description for Wan 2.1 VACE
    grounding_target_hint: str          # Default text prompt for Grounded-SAM 2 (e.g. "background wall or tent", "wooden desk")
    target_segments: List[str] = field(default_factory=lambda: ["balanced_general"])
    interest_tags: List[str] = field(default_factory=list)
    reference_image_path: str = ""      # PNG logo or product/storefront reference image
    disallowed_content: List[str] = field(default_factory=lambda: ["competitor_logo", "explicit_violence"])
    real_height_cm: Optional[float] = None  # Physical product height in cm (e.g. 20.0 for a 25 cl glass bottle)
    brand_guidelines: str = ""          # brand rules the compliance check must enforce (gateway: Project.brand_guidelines)


@dataclass
class SizeReference:
    """Visible scene object at the placement depth used to derive pixel-to-cm scale."""
    name: str                           # e.g. "red gated doorway beside ledge", "stair risers (4 steps)"
    real_height_cm: float               # known physical height in cm (door ~205, stair riser ~16.5, window ~100)
    measured_px: float                  # vertical pixel span measured on the key frame
    bbox_norm: List[float] = field(default_factory=list)  # [x1, y1, x2, y2] in 0.0..1.0 on the key frame
    px_per_cm: float = 0.0              # measured_px / real_height_cm


@dataclass
class SurfacePlacement:
    """Physical placement on a horizontal surface for `surface_object` sponsors."""
    key_frame_index: int                # 0-based frame index where surface is clearly visible & unobstructed
    key_frame_time_sec: float           # timestamp (sec) corresponding to key_frame_index
    base_xy: List[float]                # [x_px, y_px] in native video pixels ON TOP of the surface
    height_px: float                    # product's true height in pixels at base_xy
    product_real_height_cm: float       # product's real-world height in cm (from SponsorAsset.real_height_cm)
    surface_description: str            # e.g. "near stone ledge beside the stairwell"
    size_references: List[SizeReference] = field(default_factory=list)
    scale_reasoning: str = ""


@dataclass
class ComplianceReport:
    approved: bool
    brand_safety_score: int             # 0 .. 100
    detected_risks: List[str]
    existing_competitor_logos: List[str]
    notes: str


@dataclass
class SubWindow5s:
    """Wan 2.1 VACE 1.3B native 5s (81 frames @ 16fps) chained generation window."""
    sub_index: int
    start_sec: float
    end_sec: float
    num_frames_16fps: int
    overlap_frames: int = 4


@dataclass
class MacroChunk30s:
    """Iterative 30s macro-chunk (`30s + 30s + ...` across any >30s ad-spot)."""
    chunk_id: str
    chunk_index: int
    total_chunks: int
    start_sec: float
    end_sec: float
    duration_sec: float
    subwindows_5s: List[SubWindow5s] = field(default_factory=list)


@dataclass
class EditPlanJSON:
    """Row 1 output from Gemma 4 / Qwen-VL planning stage."""
    job_id: str
    selected_sponsor_id: str
    brand_name: str
    audience_match_reasoning: str
    compliance: ComplianceReport
    routing_pipeline: str               # "wan21_vace_3d" | "cotracker_2d_fast"
    placement_category: str             # "background_store" | "surface_object" | "apparel_logo" | "flat_signage"
    adspot_start_sec: float
    adspot_end_sec: float
    total_duration_sec: float
    grounded_sam2_prompt: str           # e.g. "the empty right side of the wooden desk" or "festival stage background building"
    mask_bbox_norm: List[float]         # [x1, y1, x2, y2] in 0.0..1.0
    vace_inpaint_prompt: str
    vace_negative_prompt: str
    editorial_reasoning: str
    chunks_30s: List[MacroChunk30s] = field(default_factory=list)
    surface_placement: Optional[SurfacePlacement] = None

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)


@dataclass
class FinalQAReport:
    """Row 1 post-generation QA check by VLM before delivering video to React UI."""
    qa_passed: bool
    visual_quality_score: int           # 0 .. 100
    brand_visibility_score: int         # 0 .. 100
    temporal_seam_notes: str
    recommended_action: str             # "deliver" | "fallback_2d_overlay" | "retry_higher_guidance"

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)
