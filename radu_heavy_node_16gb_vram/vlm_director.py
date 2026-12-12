"""
Row 1 VLM Director: Brand Compliance Check, Audience Edit Planning & Final QA
=============================================================================

Works 100% OFFLINE on congested hackathon Wi-Fi using the models ALREADY installed
in your local LM Studio (`http://127.0.0.1:1234`):
  - `supergemma4-26b-uncensored-v2` (26B MoE reasoning director, already installed)
  - `qwen/qwen3-vl-8b` (~5.5 GB native Vision-Language Model, ALSO already installed
    in your LM Studio! Can inspect raw video storyboard pixels & Final QA frames
    while leaving ~10.5 GB VRAM free on your 16 GB RTX 3080!)
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

from adspot_finder import (
    LMStudioClient,
    detect_scene_cuts,
    ensure_ffmpeg,
    extract_single_frame,
    probe_video,
    sanitize_bbox,
    slice_span_into_iterative_chunks,
)
from radu_heavy_node_16gb_vram.vram_guard import load_lm_studio_model_on_gpu
from shared.schemas import (
    AudienceContext,
    ComplianceReport,
    EditPlanJSON,
    FinalQAReport,
    MacroChunk30s,
    SizeReference,
    SponsorAsset,
    SubWindow5s,
    SurfacePlacement,
)


COMPLIANCE_AND_PLAN_SCHEMA: Dict[str, Any] = {
    "name": "compliance_and_edit_plan",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "compliance_approved": {"type": "boolean"},
            "brand_safety_score": {"type": "integer"},
            "detected_risks": {"type": "array", "items": {"type": "string", "maxLength": 120}, "maxItems": 6},
            "existing_competitor_logos": {"type": "array", "items": {"type": "string", "maxLength": 60}, "maxItems": 6},
            "compliance_notes": {"type": "string", "maxLength": 400},
            # Length caps stop Qwen3-VL-8B looping inside free text ("...140 meters, 141 meters...").
            "editorial_reasoning": {"type": "string", "maxLength": 500},
            "routing_pipeline": {
                "type": "string",
                "enum": ["wan21_vace_3d", "cotracker_2d_fast"],
            },
            "placement_category": {
                "type": "string",
                "enum": ["background_store", "surface_object", "apparel_logo", "flat_signage"],
            },
            "adspot_start_sec": {"type": "number"},
            "adspot_end_sec": {"type": "number"},
            "grounded_sam2_prompt": {"type": "string", "maxLength": 120},
            "mask_bbox_norm": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
            "vace_inpaint_prompt": {"type": "string", "maxLength": 600},
            "vace_negative_prompt": {"type": "string", "maxLength": 300},
        },
        "required": [
            "compliance_approved",
            "brand_safety_score",
            "detected_risks",
            "existing_competitor_logos",
            "compliance_notes",
            "editorial_reasoning",
            "routing_pipeline",
            "placement_category",
            "adspot_start_sec",
            "adspot_end_sec",
            "grounded_sam2_prompt",
            "mask_bbox_norm",
            "vace_inpaint_prompt",
            "vace_negative_prompt",
        ],
        "additionalProperties": False,
    },
}

FINAL_QA_SCHEMA: Dict[str, Any] = {
    "name": "final_qa_verdict",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "qa_passed": {"type": "boolean"},
            "visual_quality_score": {"type": "integer"},
            "brand_visibility_score": {"type": "integer"},
            "temporal_seam_notes": {"type": "string", "maxLength": 300},
            "recommended_action": {
                "type": "string",
                "enum": ["deliver", "fallback_2d_overlay", "retry_higher_guidance"],
            },
        },
        "required": [
            "qa_passed",
            "visual_quality_score",
            "brand_visibility_score",
            "temporal_seam_notes",
            "recommended_action",
        ],
        "additionalProperties": False,
    },
}

SURFACE_KEYFRAME_SCHEMA: Dict[str, Any] = {
    "name": "surface_placement_keyframe",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "selected_candidate_id": {"type": "integer"},
            "surface_description": {"type": "string", "maxLength": 160},
            "person_obstructs_surface": {"type": "boolean"},
            "selection_reasoning": {"type": "string", "maxLength": 280},
        },
        "required": [
            "selected_candidate_id",
            "surface_description",
            "person_obstructs_surface",
            "selection_reasoning",
        ],
        "additionalProperties": False,
    },
}

SURFACE_GROUNDING_SCHEMA: Dict[str, Any] = {
    "name": "surface_placement_grounding",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "surface_description": {"type": "string", "maxLength": 160},
            "base_x_px": {"type": "number"},
            "base_y_px": {"type": "number"},
            "size_references": {
                "type": "array",
                "minItems": 1,
                "maxItems": 4,
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "maxLength": 100},
                        "real_height_cm": {"type": "number"},
                        "x1_px": {"type": "number"},
                        "y1_px": {"type": "number"},
                        "x2_px": {"type": "number"},
                        "y2_px": {"type": "number"},
                        "same_depth_as_surface": {"type": "boolean"},
                    },
                    "required": [
                        "name",
                        "real_height_cm",
                        "x1_px",
                        "y1_px",
                        "x2_px",
                        "y2_px",
                        "same_depth_as_surface",
                    ],
                    "additionalProperties": False,
                },
            },
            "scale_reasoning": {"type": "string", "maxLength": 350},
        },
        "required": [
            "surface_description",
            "base_x_px",
            "base_y_px",
            "size_references",
            "scale_reasoning",
        ],
        "additionalProperties": False,
    },
}

_SOM_ROWS = ("A", "B", "C", "D", "E")
_SOM_LABELS = [f"{r}{c}" for r in _SOM_ROWS for c in (1, 2, 3)]
_SOM_ROW_ENUM = [
    "background_or_wall_above",
    "flat_top_surface",
    "vertical_front_edge",
    "wall_or_space_below",
]

SURFACE_REFINE_SOM_SCHEMA: Dict[str, Any] = {
    "name": "surface_placement_refine_som",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "row_A_location": {"type": "string", "enum": _SOM_ROW_ENUM},
            "row_B_location": {"type": "string", "enum": _SOM_ROW_ENUM},
            "row_C_location": {"type": "string", "enum": _SOM_ROW_ENUM},
            "row_D_location": {"type": "string", "enum": _SOM_ROW_ENUM},
            "row_E_location": {"type": "string", "enum": _SOM_ROW_ENUM},
            "selected_label": {"type": "string", "enum": _SOM_LABELS},
            "reason": {"type": "string", "maxLength": 220},
        },
        "required": [
            "row_A_location",
            "row_B_location",
            "row_C_location",
            "row_D_location",
            "row_E_location",
            "selected_label",
            "reason",
        ],
        "additionalProperties": False,
    },
}


def resolve_product_real_height_cm(sponsor: SponsorAsset) -> float:
    """Return physical product height in cm from the sponsor catalog, or infer a sensible default."""
    if sponsor.real_height_cm is not None and float(sponsor.real_height_cm) > 0:
        return round(float(sponsor.real_height_cm), 2)
    text = f"{sponsor.brand_name} {sponsor.campaign_title} {sponsor.default_prompt}".lower()
    if "bottle" in text:
        return 20.0
    if "can" in text:
        return 12.0
    if any(w in text for w in ("cup", "mug", "glass")):
        return 10.0
    return 15.0


def select_diverse_indices(descriptors: List[np.ndarray], max_count: int) -> List[int]:
    """Farthest-point sampling over lightweight visual descriptors so distinct shots (e.g. a
    brief unobstructed B-roll take among many presenter takes) are never dropped."""
    n = len(descriptors)
    if n <= max_count:
        return list(range(n))
    chosen = [n // 2]
    min_dists = np.full(n, np.inf, dtype=np.float32)
    while len(chosen) < max_count:
        last = descriptors[chosen[-1]]
        for j, d in enumerate(descriptors):
            dist = float(np.linalg.norm(d - last))
            if dist < min_dists[j]:
                min_dists[j] = dist
        for j in chosen:
            min_dists[j] = -1.0
        chosen.append(int(np.argmax(min_dists)))
    chosen.sort()
    return chosen


def sample_candidate_frames(
    video_path: Path,
    out_dir: Path,
    cuts: Optional[List[Any]] = None,
    max_candidates: int = 16,
) -> List[Dict[str, Any]]:
    """Sample shot-aware, visually diverse candidate frames across a video.

    Each returned item has `{'frame_index': int, 'time_sec': float, 'path': Path}`.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg_bin, ffprobe_bin = ensure_ffmpeg()
    meta = probe_video(video_path, ffprobe_bin)
    if cuts is None:
        cuts = detect_scene_cuts(video_path, ffmpeg_bin, threshold=8.0)

    boundaries = [0.0]
    for c in sorted(cuts, key=lambda x: float(x.timestamp)):
        if float(c.score) >= 8.0 and (float(c.timestamp) - boundaries[-1]) >= 0.5 and (meta.duration - float(c.timestamp)) >= 0.4:
            boundaries.append(float(c.timestamp))
    boundaries.append(meta.duration)

    segments: List[Tuple[float, float]] = [
        (boundaries[i], boundaries[i + 1]) for i in range(len(boundaries) - 1)
    ]

    # If the video has very few cuts (e.g. one long uncut shot), subdivide so we sample across time.
    min_desired = min(max_candidates, max(4, int(meta.duration // 3.0) + 1))
    sample_times: List[float] = []
    if len(segments) < min_desired:
        for t0, t1 in segments:
            seg_n = max(1, int(round(min_desired * (t1 - t0) / max(0.5, meta.duration))))
            for k in range(seg_n):
                sample_times.append(t0 + (k + 0.5) * (t1 - t0) / seg_n)
    else:
        for t0, t1 in segments:
            sample_times.append(0.5 * (t0 + t1))

    total_frames = max(1, int(round(meta.duration * meta.fps)))
    raw_items: List[Dict[str, Any]] = []
    descs: List[np.ndarray] = []
    for idx, t_sec in enumerate(sample_times):
        t_clamped = max(0.0, min(meta.duration - 0.05, t_sec))
        f_idx = max(0, min(total_frames - 1, int(round(t_clamped * meta.fps))))
        p = out_dir / f"cand_raw_{idx:02d}_f{f_idx}.jpg"
        extract_single_frame(ffmpeg_bin, video_path, t_clamped, p)
        with Image.open(p) as im:
            arr = np.asarray(im.convert("RGB").resize((48, 48)), dtype=np.float32).reshape(-1) / 255.0
        raw_items.append({"frame_index": f_idx, "time_sec": round(t_clamped, 3), "path": p})
        descs.append(arr)

    chosen = select_diverse_indices(descs, max_candidates)
    return [raw_items[i] for i in chosen]


def build_candidate_contact_sheet(candidates: List[Dict[str, Any]], out_path: Path) -> Path:
    """Arrange numbered candidate frames in a labeled grid so Qwen3-VL can pick the cleanest one."""
    with Image.open(candidates[0]["path"]) as first:
        src_w, src_h = first.size
    cols = min(4, max(1, len(candidates)))
    rows = (len(candidates) + cols - 1) // cols
    aspect = src_w / max(1, src_h)
    if aspect < 1.0:
        tile_h = 360
        tile_w = max(160, int(round(tile_h * aspect)))
    else:
        tile_w = 320
        tile_h = max(160, int(round(tile_w / aspect)))
    banner_h = 28
    sheet = Image.new("RGB", (cols * tile_w, rows * (tile_h + banner_h)), (20, 20, 24))
    draw = ImageDraw.Draw(sheet)
    for cid, item in enumerate(candidates):
        r, c = divmod(cid, cols)
        x0, y0 = c * tile_w, r * (tile_h + banner_h)
        draw.rectangle([x0, y0, x0 + tile_w - 1, y0 + banner_h - 1], fill=(15, 25, 45))
        draw.text(
            (x0 + 6, y0 + 7),
            f"ID {cid} | f={item['frame_index']} ({float(item['time_sec']):.1f}s)",
            fill=(255, 230, 80),
        )
        with Image.open(item["path"]) as im:
            tile = im.convert("RGB").resize((tile_w, tile_h), Image.Resampling.LANCZOS)
        sheet.paste(tile, (x0, y0 + banner_h))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, quality=92)
    return out_path


def render_pixel_grid_overlay(src_path: Path, dst_path: Path, step_px: Optional[int] = None) -> Tuple[int, int]:
    """Overlay a semi-transparent pixel coordinate grid (cyan X, yellow Y) onto a key frame."""
    with Image.open(src_path) as raw:
        im = raw.convert("RGBA")
    w, h = im.size
    if step_px is None:
        step_px = 200 if max(w, h) >= 1800 else 100
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)

    half = max(10, step_px // 2)
    for x in range(half, w, step_px):
        d.line([(x, 0), (x, h)], fill=(255, 255, 255, 45), width=1)
    for y in range(half, h, step_px):
        d.line([(0, y), (w, y)], fill=(255, 255, 255, 45), width=1)

    for x in range(step_px, w, step_px):
        d.line([(x, 0), (x, h)], fill=(0, 255, 255, 110), width=1)
        label = str(x)
        d.rectangle([x - 16, 2, x + 18, 16], fill=(0, 0, 0, 185))
        d.text((x - 13, 3), label, fill=(0, 255, 255, 255))
        d.rectangle([x - 16, h - 16, x + 18, h - 2], fill=(0, 0, 0, 185))
        d.text((x - 13, h - 15), label, fill=(0, 255, 255, 255))

    for y in range(step_px, h, step_px):
        d.line([(0, y), (w, y)], fill=(255, 255, 0, 110), width=1)
        label = str(y)
        d.rectangle([2, y - 7, 36, y + 7], fill=(0, 0, 0, 185))
        d.text((4, y - 6), label, fill=(255, 255, 0, 255))
        d.rectangle([w - 36, y - 7, w - 2, y + 7], fill=(0, 0, 0, 185))
        d.text((w - 34, y - 6), label, fill=(255, 255, 0, 255))

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    Image.alpha_composite(im, overlay).convert("RGB").save(dst_path, quality=94)
    return w, h


def render_som_zoom_crop(
    src_path: Path,
    coarse_xy: Tuple[float, float],
    dst_path: Path,
) -> Tuple[Dict[str, Tuple[float, float]], Tuple[int, int, int, int]]:
    """Render a 2x zoomed crop around `coarse_xy` with 5x3 labeled Set-of-Mark dots (A1..E3)."""
    with Image.open(src_path) as raw:
        im_full = raw.convert("RGB")
    w, h = im_full.size
    cx, cy = float(coarse_xy[0]), float(coarse_xy[1])

    dx_vals = [-round(w * 0.08), 0, round(w * 0.08)]
    dy_vals = [
        -round(h * 0.065),
        -round(h * 0.035),
        -round(h * 0.015),
        0,
        round(h * 0.025),
    ]
    points: Dict[str, Tuple[float, float]] = {}
    for r_name, dy in zip(_SOM_ROWS, dy_vals):
        for c_idx, dx in enumerate(dx_vals, start=1):
            lbl = f"{r_name}{c_idx}"
            px = max(12.0, min(w - 12.0, cx + dx))
            py = max(12.0, min(h - 12.0, cy + dy))
            points[lbl] = (round(px, 1), round(py, 1))

    pad_x, pad_y = int(w * 0.18), int(h * 0.12)
    x0 = max(0, int(min(p[0] for p in points.values()) - pad_x))
    x1 = min(w, int(max(p[0] for p in points.values()) + pad_x))
    y0 = max(0, int(min(p[1] for p in points.values()) - pad_y))
    y1 = min(h, int(max(p[1] for p in points.values()) + pad_y))

    scale = 2
    crop = im_full.crop((x0, y0, x1, y1)).resize(
        (max(64, (x1 - x0) * scale), max(64, (y1 - y0) * scale)),
        Image.Resampling.LANCZOS,
    )
    d = ImageDraw.Draw(crop)
    for lbl, (px, py) in points.items():
        sx, sy = (px - x0) * scale, (py - y0) * scale
        r = 4
        d.ellipse([sx - r, sy - r, sx + r, sy + r], fill=(255, 40, 40), outline=(255, 255, 255), width=2)
        d.rectangle([sx + 5, sy - 7, sx + 26, sy + 7], fill=(10, 10, 15))
        d.text((sx + 8, sy - 6), lbl, fill=(255, 240, 60))

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    crop.save(dst_path, quality=94)
    return points, (x0, y0, x1, y1)


def resolve_som_selection(
    som_result: Dict[str, Any],
    label_to_xy: Dict[str, Tuple[float, float]],
) -> Tuple[str, Tuple[float, float]]:
    """Pick the refined label from SoM output, ensuring consistency with row classifications."""
    sel = str(som_result.get("selected_label") or "C2").strip().upper()
    if sel not in label_to_xy:
        sel = "C2" if "C2" in label_to_xy else next(iter(label_to_xy))

    flat_rows = [
        r for r in _SOM_ROWS
        if str(som_result.get(f"row_{r}_location") or "") == "flat_top_surface"
    ]
    sel_row, sel_col = sel[0], sel[1:]
    if flat_rows and sel_row not in flat_rows:
        sel_idx = _SOM_ROWS.index(sel_row)
        best_row = min(flat_rows, key=lambda r: abs(_SOM_ROWS.index(r) - sel_idx))
        candidate = f"{best_row}{sel_col}"
        if candidate in label_to_xy:
            sel = candidate
    return sel, label_to_xy[sel]


def compute_height_px_from_references(
    raw_refs: List[Dict[str, Any]],
    product_real_height_cm: float,
    frame_w: int,
    frame_h: int,
) -> Tuple[float, List[SizeReference]]:
    """Derive product pixel height from grounded vertical size references at the same depth."""
    same_depth: List[SizeReference] = []
    other_depth: List[SizeReference] = []

    for ref in raw_refs or []:
        try:
            name = str(ref.get("name") or "").strip()
            real_cm = float(ref.get("real_height_cm") or 0.0)
            x1 = max(0.0, min(float(frame_w), float(ref.get("x1_px") or 0.0)))
            y1 = max(0.0, min(float(frame_h), float(ref.get("y1_px") or 0.0)))
            x2 = max(0.0, min(float(frame_w), float(ref.get("x2_px") or 0.0)))
            y2 = max(0.0, min(float(frame_h), float(ref.get("y2_px") or 0.0)))
        except Exception:
            continue
        measured_px = abs(y2 - y1)
        if not name or real_cm <= 1.0 or measured_px < 4.0:
            continue
        px_per_cm = measured_px / real_cm
        if not (0.02 <= px_per_cm <= 100.0):
            continue
        bx1, bx2 = sorted((x1, x2))
        by1, by2 = sorted((y1, y2))
        sr = SizeReference(
            name=name,
            real_height_cm=round(real_cm, 2),
            measured_px=round(measured_px, 1),
            bbox_norm=[
                round(bx1 / max(1, frame_w), 4),
                round(by1 / max(1, frame_h), 4),
                round(bx2 / max(1, frame_w), 4),
                round(by2 / max(1, frame_h), 4),
            ],
            px_per_cm=round(px_per_cm, 4),
        )
        if bool(ref.get("same_depth_as_surface", True)):
            same_depth.append(sr)
        else:
            other_depth.append(sr)

    used = same_depth if same_depth else other_depth
    if not used:
        return round(max(12.0, min(frame_h * 0.2, frame_h * 0.08)), 1), []

    ratios = sorted(r.px_per_cm for r in used)
    mid = len(ratios) // 2
    median_px_per_cm = ratios[mid] if len(ratios) % 2 == 1 else 0.5 * (ratios[mid - 1] + ratios[mid])
    height_px = median_px_per_cm * float(product_real_height_cm)
    height_px = max(6.0, min(frame_h * 0.65, height_px))
    return round(height_px, 1), used


def fit_box_to_object(bbox: List[float], obj_w_over_h: float, frame_w: int, frame_h: int) -> List[float]:
    """Largest box with the object's proportions inside `bbox`, bottom-centred so it rests on the surface.
    VACE fills the whole mask shape: a wide desk box turned a can into a wide grille."""
    x1, y1, x2, y2 = bbox
    h = y2 - y1
    w = h * obj_w_over_h * frame_h / frame_w  # normalized units differ per axis
    if w > x2 - x1:
        w = x2 - x1
        h = w * frame_w / (obj_w_over_h * frame_h)
    cx = (x1 + x2) / 2
    return [round(cx - w / 2, 4), round(y2 - h, 4), round(cx + w / 2, 4), round(y2, 4)]


def object_aspect(image_path: str) -> Optional[float]:
    """Width/height of the visible pixels (alpha bounding box) of a sponsor image."""
    try:
        from PIL import Image
        im = Image.open(image_path)
        box = (im.split()[3] if im.mode == "RGBA" else im.convert("L")).getbbox()
        return (box[2] - box[0]) / (box[3] - box[1]) if box else None
    except Exception:
        return None


def build_5s_subwindows(chunk_start: float, chunk_end: float, vace_fps: int = 16) -> List[SubWindow5s]:
    """
    Break a 30s macro-chunk into chained ~5.0s (81 frames @ 16fps) Wan 2.1 VACE 1.3B
    generation windows with 4-frame overlap for flicker-free temporal chaining.
    """
    win_sec = 81.0 / float(vace_fps)  # 5.0625s native Wan 2.1 VACE training length
    step_sec = (81 - 4) / float(vace_fps)  # 4.8125s advance (4-frame overlap)
    windows: List[SubWindow5s] = []
    cursor = chunk_start
    idx = 1
    while cursor < chunk_end - 0.15:
        w_end = min(chunk_end, cursor + win_sec)
        n_frames = max(17, int(round((w_end - cursor) * vace_fps)))
        # Wan 2.1 VAE requires frame count of form 4*k + 1 (e.g. 17, 33, 49, 65, 81)
        n_frames = min(81, max(17, ((n_frames - 1) // 4) * 4 + 1))
        windows.append(
            SubWindow5s(
                sub_index=idx,
                start_sec=round(cursor, 3),
                end_sec=round(w_end, 3),
                num_frames_16fps=n_frames,
                overlap_frames=4 if idx > 1 else 0,
            )
        )
        if w_end >= chunk_end - 1e-3:
            break
        cursor += step_sec
        idx += 1
    return windows


class VLMDirector:
    def __init__(
        self,
        lm_studio_url: str = "http://127.0.0.1:1234",
        preferred_model: str = "auto",
    ):
        # LMS_TIMEOUT_SEC: one model call. 240 s fits an 8B on the GPU; a 35B split GPU/CPU needs more.
        self.client = LMStudioClient(base_url=lm_studio_url, timeout=int(os.environ.get("LMS_TIMEOUT_SEC", "240")))
        self.preferred_model = preferred_model

    def _pick_model(self, prefer_vision_for_qa: bool = False) -> tuple[str, bool]:
        model_id, is_vlm = self._pick_model_id(prefer_vision_for_qa)
        state = next((m.get("state") for m in self.client.list_models_detailed() if m.get("id") == model_id), "")
        if state != "loaded" and not load_lm_studio_model_on_gpu(model_id, base_url=self.client.base_url):
            print(f"[VLM Director] Could not pre-load {model_id} on GPU; falling back to LM Studio JIT load.")
        return model_id, is_vlm

    def _pick_model_id(self, prefer_vision_for_qa: bool = False) -> tuple[str, bool]:
        models = self.client.list_models_detailed()
        non_embed = [m for m in models if m.get("type") != "embeddings"]
        if not non_embed:
            raise RuntimeError("No LLM/VLM models found in LM Studio.")

        if self.preferred_model and self.preferred_model != "auto":
            low = self.preferred_model.lower()
            m = next((x for x in non_embed if low in x.get("id", "").lower()), None)
            if m:
                return m["id"], (m.get("type") == "vlm")

        # If a model is already loaded in VRAM right now, prefer keeping it warm
        # to avoid 15 GB reload latency on every call, unless pixel QA explicitly needs VLM.
        loaded = [m for m in non_embed if m.get("state") == "loaded"]
        if prefer_vision_for_qa:
            loaded_vlm = next((m for m in loaded if m.get("type") == "vlm"), None)
            if loaded_vlm:
                return loaded_vlm["id"], True
            # QA must see the rendered frame: JIT-load the VLM rather than ask a text-only model.
            qwen_vl = next((m for m in non_embed if "qwen3-vl-8b" in m.get("id", "").lower()), None)
            if qwen_vl:
                return qwen_vl["id"], True

        if loaded:
            gemma_loaded = next((m for m in loaded if "gemma" in m.get("id", "").lower()), loaded[0])
            return gemma_loaded["id"], (gemma_loaded.get("type") == "vlm")

        # If nothing is currently loaded in VRAM, `qwen/qwen3-vl-8b` (~5.5 GB, native vision)
        # or `supergemma4-26b-uncensored-v2` are both pre-installed locally!
        qwen_vl = next((m for m in non_embed if "qwen3-vl-8b" in m.get("id", "").lower()), None)
        if prefer_vision_for_qa and qwen_vl:
            return qwen_vl["id"], True

        gemma = next((m for m in non_embed if "gemma" in m.get("id", "").lower()), non_embed[0])
        return gemma["id"], (gemma.get("type") == "vlm")

    def plan_surface_placement(
        self,
        sponsor: SponsorAsset,
        video_summary: Dict[str, Any],
        candidate_frames: Optional[List[Dict[str, Any]]] = None,
        video_path: Optional[Any] = None,
        key_frame_path: Optional[Any] = None,
        key_frame_time_sec: Optional[float] = None,
        model_id: Optional[str] = None,
    ) -> Optional[SurfacePlacement]:
        """Compute physical placement (`key_frame_index`, `base_xy`, `height_px`, `size_references`)
        for a `surface_object` sponsor via a 3-stage Qwen3-VL flow:
          1. Pick the cleanest, person-free candidate frame from a numbered contact sheet sampled
             across the video (skipped when only 1 candidate frame is provided).
          2. Measure coarse `base_xy` ON TOP of the foreground/midground horizontal surface and
             2-3 visible same-depth vertical size references on a pixel-gridded key frame; compute
             `height_px` deterministically from the median reference scale and `sponsor.real_height_cm`.
          3. Refine `base_xy` on a 2x zoomed Set-of-Mark crop (rows A..E classified top-to-bottom)
             so the base point sits squarely on the upward-facing horizontal top plane, not on a
             vertical front lip or distant building.
        """
        if model_id is None:
            model_id, is_vlm = self._pick_model(prefer_vision_for_qa=True)
            if not is_vlm:
                return None

        real_h_cm = resolve_product_real_height_cm(sponsor)
        fps = float(video_summary.get("fps") or 30.0)
        frame_w = int(video_summary.get("width") or 1280)
        frame_h = int(video_summary.get("height") or 720)

        with tempfile.TemporaryDirectory(prefix="vlm_surface_") as tmp:
            tmp_dir = Path(tmp)
            candidates: List[Dict[str, Any]] = []
            if candidate_frames:
                for item in candidate_frames:
                    p = Path(item["path"])
                    if p.exists():
                        candidates.append(
                            {
                                "frame_index": int(item["frame_index"]),
                                "time_sec": float(item.get("time_sec", int(item["frame_index"]) / max(1.0, fps))),
                                "path": p,
                            }
                        )
            elif video_path and Path(video_path).exists():
                candidates = sample_candidate_frames(Path(video_path), tmp_dir / "cands", max_candidates=16)
            elif key_frame_path and Path(key_frame_path).exists():
                t_sec = float(key_frame_time_sec or 0.0)
                candidates = [
                    {
                        "frame_index": max(0, int(round(t_sec * fps))),
                        "time_sec": round(t_sec, 3),
                        "path": Path(key_frame_path),
                    }
                ]

            if not candidates:
                return None

            # Stage 1: Pick the cleanest unobstructed candidate frame from the contact sheet.
            surface_hint = sponsor.grounding_target_hint or "a near flat horizontal surface (table, desk, ledge, counter)"
            if len(candidates) > 1:
                sheet_path = build_candidate_contact_sheet(candidates, tmp_dir / "candidate_sheet.jpg")
                pick_res = self.client.chat_json(
                    model=model_id,
                    system_prompt=(
                        "You pick the single best key frame from a numbered grid of video frames to stand a "
                        f"physical product ({sponsor.brand_name}, {real_h_cm:.0f} cm tall) upright on a flat "
                        "horizontal surface (table, desk, counter, stone ledge, parapet, shelf).\n"
                        "Rules:\n"
                        "1. Pick a tile where a real foreground or mid-ground flat horizontal surface is CLEARLY "
                        "visible and COMPLETELY UNOBSTRUCTED — NO person standing in front of or overlapping it.\n"
                        "2. Do NOT pick a tile where a presenter blocks the surface if another tile shows the "
                        "same scene/surface with nobody in front of it.\n"
                        "3. Avoid distant background buildings or roofs."
                    ),
                    user_prompt=(
                        f"Inspect the {len(candidates)} numbered tiles (ID 0 .. ID {len(candidates) - 1}). "
                        f"Product: {sponsor.brand_name} ({real_h_cm:.0f} cm tall, hint: '{surface_hint}'). "
                        "Which single tile ID has the cleanest, unobstructed view of a flat horizontal surface?"
                    ),
                    image_paths=[sheet_path],
                    json_schema=SURFACE_KEYFRAME_SCHEMA,
                    reasoning_effort="none",
                    max_tokens=600,
                )
                cid = max(0, min(len(candidates) - 1, int(pick_res.get("selected_candidate_id", 0))))
                chosen = candidates[cid]
                surface_desc = str(pick_res.get("surface_description") or surface_hint).strip()
            else:
                chosen = candidates[0]
                surface_desc = surface_hint

            chosen_path = Path(chosen["path"])
            grid_path = tmp_dir / "key_frame_grid.jpg"
            actual_w, actual_h = render_pixel_grid_overlay(chosen_path, grid_path)
            frame_w, frame_h = actual_w, actual_h

            # Stage 2: Measure coarse base_xy and 2-3 same-depth vertical size references on the gridded key frame.
            ground_res = self.client.chat_json(
                model=model_id,
                system_prompt=(
                    "You are a 3D photogrammetry & virtual product placement director measuring pixel coordinates.\n"
                    "The attached frame has a pixel coordinate grid overlaid: cyan vertical lines show X pixels "
                    "(0..width), yellow horizontal lines show Y pixels (0..height), and faint white lines mark midpoints.\n"
                    "Tasks:\n"
                    f"1. Pick `(base_x_px, base_y_px)` for the bottom center of a {real_h_cm:.0f} cm tall product "
                    "standing upright ON TOP OF a near foreground/midground flat horizontal surface.\n"
                    "   - CRITICAL: Place `(base_x_px, base_y_px)` ON THE UPWARD-FACING FLAT TOP SURFACE itself "
                    "(with open background/air directly above it), NOT on a vertical wall face, NOT on an underside "
                    "lip/molding, NOT on a distant background building behind it, and NOT covered by captions.\n"
                    "2. Measure 2 to 3 DIFFERENT visible vertical size references AT THE SAME DEPTH as the chosen "
                    "surface, reading `y1_px` (top) and `y2_px` (bottom) carefully from the yellow Y-axis ruler:\n"
                    "   - Standard heights: doorway/gate = 200-210 cm, single stair riser = 16-17 cm (or N risers = "
                    "16.5*N cm), handrail/railing = 90-100 cm, basement/small window = 85-100 cm, full window = "
                    "140-160 cm, standing adult = 170 cm, seated torso+head = 70 cm, desk height = 75 cm.\n"
                    "   - Set `same_depth_as_surface: true` for objects physically part of or right beside the same "
                    "surface structure (e.g., adjacent doorway/railing/steps/window on the same ledge/wall, or "
                    "desk/monitor/person at the table), and `false` for distant background buildings."
                ),
                user_prompt=(
                    f"Image size: {frame_w}x{frame_h} px. Target surface: '{surface_desc}'. "
                    f"Product: {sponsor.brand_name} (real_height_cm = {real_h_cm:.1f} cm). "
                    "Use the cyan (X) and yellow (Y) pixel grid lines to report `(base_x_px, base_y_px)` ON TOP of "
                    "the near flat surface and 2-3 vertical `size_references` with tight `[x1_px, y1_px, x2_px, y2_px]`."
                ),
                image_paths=[grid_path],
                json_schema=SURFACE_GROUNDING_SCHEMA,
                reasoning_effort="none",
                max_tokens=1400,
            )

            coarse_x = max(8.0, min(frame_w - 8.0, float(ground_res.get("base_x_px", frame_w * 0.5))))
            coarse_y = max(8.0, min(frame_h - 8.0, float(ground_res.get("base_y_px", frame_h * 0.55))))
            surface_desc = str(ground_res.get("surface_description") or surface_desc).strip()
            scale_reasoning = str(ground_res.get("scale_reasoning") or "").strip()

            height_px, used_refs = compute_height_px_from_references(
                list(ground_res.get("size_references") or []),
                product_real_height_cm=real_h_cm,
                frame_w=frame_w,
                frame_h=frame_h,
            )

            # Stage 3: Set-of-Mark 2x zoomed refinement to snap base_xy cleanly onto the flat top plane.
            base_x, base_y = coarse_x, coarse_y
            try:
                som_path = tmp_dir / "key_frame_som.jpg"
                label_to_xy, _ = render_som_zoom_crop(chosen_path, (coarse_x, coarse_y), som_path)
                som_res = self.client.chat_json(
                    model=model_id,
                    system_prompt=(
                        "You inspect 5 horizontal rows of red dots (Row A = A1..A3 at top, Row B = B1..B3, "
                        "Row C = C1..C3, Row D = D1..D3, Row E = E1..E3 at bottom) on a zoomed crop.\n"
                        "Step 1: Classify EACH row A..E by what its red dots physically touch:\n"
                        "  - `background_or_wall_above`: dots on air, sky, or a vertical/sloped wall behind/above the surface.\n"
                        "  - `flat_top_surface`: dots sitting ON TOP OF the upward-facing flat horizontal plane "
                        "(tabletop, ledge top, shelf top) where gravity holds an upright object.\n"
                        "  - `vertical_front_edge`: dots on the vertical front side, rough edge, fascia, or thick lip.\n"
                        "  - `wall_or_space_below`: dots on the wall, molding, window, or space underneath the surface.\n"
                        "Step 2: Pick `selected_label` from a row classified as `flat_top_surface` with clear open space above it."
                    ),
                    user_prompt=(
                        f"Target surface: '{surface_desc}'. Classify rows A, B, C, D, E from top to bottom, "
                        "then pick the single best label from A1..E3 sitting squarely ON TOP of the flat horizontal surface."
                    ),
                    image_paths=[som_path],
                    json_schema=SURFACE_REFINE_SOM_SCHEMA,
                    reasoning_effort="none",
                    max_tokens=450,
                )
                _, (base_x, base_y) = resolve_som_selection(som_res, label_to_xy)
            except Exception as exc:
                print(f"[VLM Director] SoM base_xy refinement skipped ({exc}); keeping coarse grid point.")

            if used_refs:
                ref_summary = "; ".join(
                    f"{r.name}: {r.measured_px:.1f} px / {r.real_height_cm:.1f} cm = {r.px_per_cm:.3f} px/cm"
                    for r in used_refs
                )
                derived_note = (
                    f"Derived height_px={height_px:.1f} px for {real_h_cm:.1f} cm product "
                    f"from {len(used_refs)} reference(s) [{ref_summary}]."
                )
                scale_reasoning = f"{derived_note} {scale_reasoning}".strip()

            return SurfacePlacement(
                key_frame_index=int(chosen["frame_index"]),
                key_frame_time_sec=round(float(chosen["time_sec"]), 3),
                base_xy=[round(float(base_x), 1), round(float(base_y), 1)],
                height_px=round(float(height_px), 1),
                product_real_height_cm=round(float(real_h_cm), 2),
                surface_description=surface_desc,
                size_references=used_refs,
                scale_reasoning=scale_reasoning,
            )

    def plan_and_check_compliance(
        self,
        job_id: str,
        video_summary: Dict[str, Any],
        scenes_summary: List[Dict[str, Any]],
        sponsor: SponsorAsset,
        audience: AudienceContext,
        audience_match_note: str,
        requested_duration: str = "auto",
        chunk_size_sec: float = 15.0,
        storyboard_b64: Optional[str] = None,
        storyboard_temp_path: Optional[Any] = None,
        key_frame_path: Optional[Any] = None,
        key_frame_time_sec: Optional[float] = None,
        candidate_frames: Optional[List[Dict[str, Any]]] = None,
        video_path: Optional[Any] = None,
    ) -> EditPlanJSON:
        # The mask box must come from a model that can see the frames; a text-only model guesses blindly.
        try:
            model_id, is_vlm = self._pick_model(prefer_vision_for_qa=True)
        except Exception as exc:  # LM Studio down: the chat call below fails too and the heuristic plan is used
            print(f"[VLM Director] No planner model ({exc}); using the heuristic plan.")
            model_id, is_vlm = "", False
        vid_dur = float(video_summary.get("duration", 30.0))

        # For `surface_object` sponsors, resolve the unobstructed key frame, base_xy, and scale first
        # so the main compliance/plan call can also inspect that clean key frame.
        surface_placement: Optional[SurfacePlacement] = None
        effective_key_frame_path = key_frame_path
        effective_key_frame_time = key_frame_time_sec
        if is_vlm and sponsor.placement_mode == "surface_object" and (candidate_frames or video_path or key_frame_path):
            try:
                surface_placement = self.plan_surface_placement(
                    sponsor=sponsor,
                    video_summary=video_summary,
                    candidate_frames=candidate_frames,
                    video_path=video_path,
                    key_frame_path=key_frame_path,
                    key_frame_time_sec=key_frame_time_sec,
                    model_id=model_id,
                )
                if surface_placement and candidate_frames:
                    matched = next(
                        (c for c in candidate_frames if int(c["frame_index"]) == surface_placement.key_frame_index),
                        None,
                    )
                    if matched and Path(matched["path"]).exists():
                        effective_key_frame_path = Path(matched["path"])
                        effective_key_frame_time = float(matched["time_sec"])
            except Exception as exc:
                print(f"[VLM Director] Surface placement planning failed ({exc}); continuing without surface_placement.")

        sys_prompt = (
            "You are the Lead Brand-Safety Compliance & Virtual Product Placement Architect for a "
            "Creator-Sponsor & Festival Dynamic Ad Platform.\n"
            "Given a video's continuous scenes, audience demographics, and matched Sponsor Asset:\n"
            "1. Run a Brand Compliance check (`compliance_approved`, `brand_safety_score` 1-100, any risks).\n"
            "2. Choose `routing_pipeline`: use `'cotracker_2d_fast'` ONLY for flat 2D surface/screen/wall/shirt "
            "logo overlays where planar point tracking suffices; use `'wan21_vace_3d'` for 3D objects on desks, "
            "festival background pop-up stores (e.g. Victoria's Secret beauty store or Gaming store), or complex "
            "occluded lighting integrations.\n"
            "3. Pick the best continuous scene `[adspot_start_sec, adspot_end_sec]` (can be >30s — our engine "
            "slices >30s spans into iterative 30s chunks and 5s VACE windows automatically!).\n"
            "4. Produce `grounded_sam2_prompt` (exact physical region to segment, e.g. 'empty right side of wooden "
            "desk', 'festival stage background wall', 'speaker shirt chest') and normalized `mask_bbox_norm` "
            "`[x1, y1, x2, y2]` in `0.0..1.0` measured on the LAST attached image (one full video frame), never on "
            "the storyboard sheet. Keep it tight around the placement region (a can: a small box resting on the "
            "desk surface; a background store: wall area beside the person). The box must "
            "NEVER overlap a person, face or body: it is erased and regenerated, so anything inside it is lost.\n"
            "5. Author `vace_inpaint_prompt` tailored to the sponsor and audience."
        )

        user_prompt = (
            f"VIDEO SUMMARY: {video_summary}\n"
            f"AUDIENCE & VENUE CONTEXT: venue='{audience.event_or_venue}', city='{audience.location_city}', "
            f"female={int(audience.female_ratio*100)}%, male={int(audience.male_ratio*100)}%, "
            f"segment={audience.dominant_segment()}, interests={audience.interests}\n"
            f"MATCHED SPONSOR: brand='{sponsor.brand_name}', campaign='{sponsor.campaign_title}', "
            f"mode='{sponsor.placement_mode}', preferred_pipeline='{sponsor.prefer_pipeline}', "
            f"real_height_cm={sponsor.real_height_cm}, "
            f"grounding_hint='{sponsor.grounding_target_hint}', brief='{sponsor.default_prompt}'\n"
            + (f"BRAND GUIDELINES (compliance must check the video against these): {sponsor.brand_guidelines}\n"
               if sponsor.brand_guidelines else "")
            + f"REQUESTED ADSPOT DURATION: {requested_duration} (chunk_size={chunk_size_sec}s)\n\n"
            f"CONTINUOUS SCENES:\n{scenes_summary}"
        )

        imgs = [p for p in (storyboard_temp_path, effective_key_frame_path) if p] if is_vlm else []
        imgs = imgs or None
        if effective_key_frame_path and effective_key_frame_time is not None:
            user_prompt += f"\n\nLAST IMAGE = full frame at {effective_key_frame_time}s (use it for mask_bbox_norm)."
        try:
            res = self.client.chat_json(
                model=model_id,
                system_prompt=sys_prompt,
                user_prompt=user_prompt,
                image_paths=imgs,
                json_schema=COMPLIANCE_AND_PLAN_SCHEMA,
                reasoning_effort="none",
                max_tokens=3000,  # 1100 truncated Qwen-VL's plan JSON mid-field
            )
        except Exception as exc:
            # Deterministic zero-downtime fallback so live hackathon demos never fail
            best_sc = max(scenes_summary, key=lambda s: float(s.get("suitability_score", 50.0))) if scenes_summary else {
                "start_sec": 0.0, "end_sec": min(vid_dur, 30.0)
            }
            default_bbox = (
                [0.58, 0.14, 0.92, 0.56] if sponsor.placement_mode == "background_store"
                else ([0.42, 0.50, 0.58, 0.70] if sponsor.placement_mode == "apparel_logo" else [0.62, 0.56, 0.86, 0.90])
            )
            res = {
                "compliance_approved": True,
                "brand_safety_score": 0,  # 0 = not checked
                "detected_risks": [],
                "existing_competitor_logos": [],
                "compliance_notes": f"NOT checked: LLM planner unavailable ({exc}); heuristic plan used, review manually.",
                "editorial_reasoning": f"Selected stable continuous scene ({best_sc['start_sec']}s-{best_sc['end_sec']}s) matching {sponsor.brand_name}.",
                "routing_pipeline": sponsor.prefer_pipeline,
                "placement_category": sponsor.placement_mode,
                "adspot_start_sec": float(best_sc["start_sec"]),
                "adspot_end_sec": float(best_sc["end_sec"]),
                "grounded_sam2_prompt": sponsor.grounding_target_hint,
                "mask_bbox_norm": default_bbox,
                "vace_inpaint_prompt": sponsor.default_prompt,
                "vace_negative_prompt": "blurry, floating artifact, warped brand logo, flickering, watermark",
            }

        placement_cat = str(res.get("placement_category") or sponsor.placement_mode)
        if (
            is_vlm
            and placement_cat == "surface_object"
            and surface_placement is None
            and (candidate_frames or video_path or key_frame_path)
        ):
            try:
                surface_placement = self.plan_surface_placement(
                    sponsor=sponsor,
                    video_summary=video_summary,
                    candidate_frames=candidate_frames,
                    video_path=video_path,
                    key_frame_path=key_frame_path,
                    key_frame_time_sec=key_frame_time_sec,
                    model_id=model_id,
                )
            except Exception as exc:
                print(f"[VLM Director] Late surface placement planning failed ({exc}).")

        # Clamp & compute iterative 30s chunks + internal 5s Wan 2.1 VACE subwindows
        g_start = max(0.0, min(vid_dur - 0.5, float(res["adspot_start_sec"])))
        g_end = max(g_start + 0.5, min(vid_dur, float(res["adspot_end_sec"])))
        if str(requested_duration).lower() != "auto":
            req_d = float(requested_duration)
            if vid_dur <= req_d:
                g_start, g_end = 0.0, vid_dur
            else:
                g_start = max(0.0, min(vid_dur - req_d, g_start))
                g_end = g_start + req_d

        raw_chunks = slice_span_into_iterative_chunks(g_start, g_end, chunk_size=chunk_size_sec)
        macro_chunks: List[MacroChunk30s] = []
        for idx, (cs, ce) in enumerate(raw_chunks, start=1):
            macro_chunks.append(
                MacroChunk30s(
                    chunk_id=f"chunk_{idx:03d}",
                    chunk_index=idx,
                    total_chunks=len(raw_chunks),
                    start_sec=cs,
                    end_sec=ce,
                    duration_sec=round(ce - cs, 3),
                    subwindows_5s=build_5s_subwindows(cs, ce, vace_fps=16),
                )
            )

        mask_bbox = sanitize_bbox(res.get("mask_bbox_norm"))
        aspect = object_aspect(sponsor.reference_image_path) if sponsor.reference_image_path else None
        if aspect and placement_cat == "surface_object":
            mask_bbox = fit_box_to_object(
                mask_bbox, aspect, int(video_summary.get("width", 1280)), int(video_summary.get("height", 720))
            )

        compliance = ComplianceReport(
            approved=bool(res.get("compliance_approved", True)),
            brand_safety_score=max(0, min(100, int(res.get("brand_safety_score") or 0))),
            detected_risks=list(res.get("detected_risks") or []),
            existing_competitor_logos=list(res.get("existing_competitor_logos") or []),
            notes=str(res.get("compliance_notes") or ""),
        )

        return EditPlanJSON(
            job_id=job_id,
            selected_sponsor_id=sponsor.sponsor_id,
            brand_name=sponsor.brand_name,
            audience_match_reasoning=audience_match_note,
            compliance=compliance,
            routing_pipeline=str(res.get("routing_pipeline") or sponsor.prefer_pipeline),
            placement_category=placement_cat,
            adspot_start_sec=round(g_start, 3),
            adspot_end_sec=round(g_end, 3),
            total_duration_sec=round(g_end - g_start, 3),
            grounded_sam2_prompt=str(res.get("grounded_sam2_prompt") or sponsor.grounding_target_hint),
            mask_bbox_norm=mask_bbox,
            vace_inpaint_prompt=str(res.get("vace_inpaint_prompt") or sponsor.default_prompt),
            vace_negative_prompt=str(
                res.get("vace_negative_prompt") or "blurry, warped text, floating object, flickering"
            ),
            editorial_reasoning=str(res.get("editorial_reasoning") or ""),
            chunks_30s=macro_chunks,
            surface_placement=surface_placement,
        )

    def run_final_qa(
        self,
        brand_name: str,
        placement_category: str,
        vace_prompt: str,
        sample_frame_path: Optional[Any] = None,
        driver_used: str = "wan21_vace",
    ) -> FinalQAReport:
        """Post-render QA inspection before shipping the customized video to the UI."""
        try:
            model_id, is_vlm = self._pick_model(prefer_vision_for_qa=True)
            imgs = [sample_frame_path] if (is_vlm and sample_frame_path) else None
            res = self.client.chat_json(
                model=model_id,
                system_prompt=(
                    "You are the Final Quality-Assurance Inspector for AI sponsor placements. "
                    "Evaluate whether the rendered placement integrates cleanly and meets brand standards."
                ),
                user_prompt=(
                    f"Brand: {brand_name} | Category: {placement_category} | Engine: {driver_used}\n"
                    f"Target visual specification: {vace_prompt}\n"
                    "Return QA verdict JSON."
                ),
                image_paths=imgs,
                json_schema=FINAL_QA_SCHEMA,
                reasoning_effort="none",
                max_tokens=450,
            )
            # Report the model's verdict as-is: no default "pass", no score floor.
            return FinalQAReport(
                qa_passed=bool(res.get("qa_passed", False)),
                visual_quality_score=max(0, min(100, int(res.get("visual_quality_score") or 0))),
                brand_visibility_score=max(0, min(100, int(res.get("brand_visibility_score") or 0))),
                temporal_seam_notes=str(res.get("temporal_seam_notes") or "") + ("" if is_vlm else " [text-only model: frame not inspected]"),
                recommended_action=str(res.get("recommended_action") or "manual_review"),
            )
        except Exception as exc:
            return FinalQAReport(
                qa_passed=False,
                visual_quality_score=0,
                brand_visibility_score=0,
                temporal_seam_notes=f"QA not run: {exc}",
                recommended_action="manual_review",
            )
