"""Gemini Interactions API backend for the Studio gateway: replaces the 16 GB heavy node (LM Studio + Wan 2.1 VACE)
with Google's hosted multimodal models, so a job needs no local AI model and no GPU.

  plan_and_comply  -> Gemini 4 Neon (Interactions API): brand safety + where/how the sponsor goes, EditPlanJSON shape
  edit_chunk       -> Full Nano Banana 3 (Interactions API, 2K, high thinking, native aspect ratio, multi-turn)
                      + Gemini Omni 1.2 Flash direct uploaded-video editing via Files API (default: video_edit),
                      preserving faces, lip sync, motion and camera path; optional GEMINI_VIDEO_ROUTE=keyframe_bridge
  final_qa         -> Gemini 4 Neon (Interactions API) inspects a mid-chunk rendered frame

Enabled when GEMINI_API_KEY is set (repo-root .env); GEMINI_API_KEY_FALLBACK takes over if it expires. Omni bills ~$0.07 per output second at 720p plus a few cents
per Nano Banana 2K anchor, so GEMINI_MAX_EDIT_SEC (default 30) caps how much of a video one job edits.
"""
from __future__ import annotations

import asyncio
import base64
import functools
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
ENGINE_DIR = ROOT_DIR / "engine"
for p in (ROOT_DIR, ENGINE_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import dispatcher  # noqa: E402  (loads the repo-root .env)

PLACEMENTS = ("background_store", "surface_object", "apparel_logo", "flat_signage")
MAX_EDIT_SEC = float(os.environ.get("GEMINI_MAX_EDIT_SEC", "30"))

_PLAN_SYSTEM = (
    "You are the director of a product-placement editor. You see a storyboard (contact sheet) and one full-size key "
    "frame of a creator's video, the sponsor and the audience. Decide whether the video is brand-safe for the sponsor "
    "and how to place the sponsor so it looks filmed, not pasted. Return JSON only:\n"
    '{"approved": true, "brand_safety_score": 0-100, "detected_risks": ["..."], "existing_competitor_logos": ["..."], '
    '"compliance_notes": "one sentence", "placement_category": "background_store|surface_object|apparel_logo|flat_signage", '
    '"target": "what in the frame receives the sponsor, e.g. the empty right side of the wooden desk", '
    '"mask_bbox_norm": [x1, y1, x2, y2], '
    '"edit_instruction": "one imperative sentence for an image/video editor: what to add or change and where, '
    'matching the scene light and perspective; say that everything else stays exactly the same", '
    '"adspot_start_sec": 0.0, "adspot_end_sec": 0.0, "reasoning": "one or two sentences"}\n'
    "Describe where by naming the physical object or surface (\"on the blue-clothed table behind the presenter\"), "
    "never by position in the frame (\"left side of the frame\"): the camera may move during the video. "
    "mask_bbox_norm is on the key frame, 0..1. Never place anything over a face. Refuse (approved=false) for "
    "violence, nudity, minors in a risky context, hate, or a competitor of the sponsor dominating the frame."
)


def _key_fallback(fn):
    """Runs a Gemini step; if the key turns out expired or out of credit, retries it once on the fallback key."""
    @functools.wraps(fn)
    def run(*a, **kw):
        try:
            return fn(*a, **kw)
        except Exception as e:
            if not dispatcher.rotate_gemini_key(e):
                raise
            print(f"[gemini] primary key rejected ({str(e)[:160]}); retrying on GEMINI_API_KEY_FALLBACK", flush=True)
            return fn(*a, **kw)
    return run


def enabled() -> bool:
    return bool(dispatcher.gemini_api_key())


def video_route() -> str:
    """Resolve the active Gemini video editing route:
      - `video_edit` (default): Files API uploaded-video editing with Omni 1.2 Flash + Full Nano Banana 3 anchors.
      - `keyframe_bridge` (alias `omni`): image-only multi-turn Nano Banana 3 boundary keyframes bridged by Omni.
    """
    raw = os.environ.get("GEMINI_VIDEO_ROUTE", "video_edit").strip().lower()
    if raw in ("keyframe_bridge", "omni", "bridge"):
        return "keyframe_bridge"
    return "video_edit"


def route_label() -> str:
    if video_route() == "keyframe_bridge":
        return "Full Nano Banana 3 + Omni 1.2 Flash (keyframe bridge)"
    return "Full Nano Banana 3 + Omni 1.2 Flash (direct video edit)"


def describe() -> Dict[str, Any]:
    return {
        "status": "ok" if enabled() else "no_key",
        "api": "interactions",
        "video_route": video_route(),
        "director": dispatcher.GEMINI_DIRECTOR_MODEL,
        "image_model": dispatcher.GEMINI_IMAGE_MODEL,
        "image_size": dispatcher.GEMINI_IMAGE_SIZE,
        "image_thinking": dispatcher.GEMINI_IMAGE_THINKING,
        "video_model": dispatcher.GEMINI_VIDEO_MODEL,
        "resolution": dispatcher.OMNI_RESOLUTION,
        "max_edit_sec": MAX_EDIT_SEC,
    }


def _json(txt: str) -> Dict[str, Any]:
    m = re.search(r"\{.*\}", txt, flags=re.S)
    return json.loads(m.group(0) if m else txt)


def _img_part(b64: str, mime_type: str = "image/jpeg") -> dict:
    return {"type": "image", "mime_type": mime_type, "data": b64}


def _chunks(start: float, end: float, size: float) -> List[Dict[str, Any]]:
    total = max(0.1, end - start)
    n = max(1, int(-(-total // size)))
    step = total / n
    out = []
    for i in range(n):
        s = start + i * step
        e = end if i == n - 1 else s + step
        out.append({"chunk_id": f"chunk_{i + 1:02d}", "chunk_index": i, "total_chunks": n, "start_sec": round(s, 3),
                    "end_sec": round(e, 3), "duration_sec": round(e - s, 3), "subwindows_5s": []})
    return out


@_key_fallback
def plan_and_comply(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Same request body as the heavy node's /v1/plan_and_comply; returns the EditPlanJSON dict."""
    from omni_video import ask_neon

    sp, aud = payload["sponsor"], payload.get("audience") or {}
    dur = float(payload["video_summary"].get("duration", 0.0))
    scenes = [{k: s.get(k) for k in ("start_sec", "end_sec", "suitability_score", "has_speech") if k in s}
              for s in payload.get("scenes_summary") or []][:40]
    text = (f"Sponsor: {sp.get('brand_name')} - {sp.get('campaign_title')} (category {sp.get('category')}, "
            f"preferred placement {sp.get('placement_mode')}). Look: {sp.get('default_prompt')}\n"
            f"Brand guidelines: {sp.get('brand_guidelines') or 'none'}\n"
            f"Audience: {json.dumps(aud)}\nMatch note: {payload.get('audience_match_note', '')}\n"
            f"Video: {dur:.1f}s. Scenes: {json.dumps(scenes)}\n"
            f"Key frame is at {payload.get('key_frame_time_sec')}s. Requested ad-spot length: "
            f"{payload.get('adspot_duration', 'auto')} (auto = the best continuous scene, at most {MAX_EDIT_SEC:.0f}s).")
    parts: List[dict] = []
    if payload.get("storyboard_jpeg_b64"):
        parts += [{"type": "text", "text": "Storyboard:"}, _img_part(payload["storyboard_jpeg_b64"])]
    if payload.get("key_frame_jpeg_b64"):
        parts += [{"type": "text", "text": "Key frame:"}, _img_part(payload["key_frame_jpeg_b64"])]
    if sp.get("reference_image_path") and Path(sp["reference_image_path"]).exists():
        ref = base64.b64encode(Path(sp["reference_image_path"]).read_bytes()).decode("ascii")
        parts += [{"type": "text", "text": "Sponsor reference image:"}, _img_part(ref, mime_type="image/png")]
    parts.append({"type": "text", "text": text})
    raw, model = asyncio.run(ask_neon(parts, system_instruction=_PLAN_SYSTEM, json_mode=True, timeout=120.0))
    d = _json(raw)

    s0 = max(0.0, min(float(d.get("adspot_start_sec") or 0.0), dur))
    s1 = float(d.get("adspot_end_sec") or 0.0)
    if s1 <= s0 + 0.5:
        s1 = dur
    s1 = min(s1, dur, s0 + MAX_EDIT_SEC)
    bbox = d.get("mask_bbox_norm") or [0.3, 0.3, 0.7, 0.7]
    bbox = [min(1.0, max(0.0, float(v))) for v in (list(bbox) + [0.7] * 4)[:4]]
    place = d.get("placement_category") if d.get("placement_category") in PLACEMENTS else sp.get("placement_mode")
    instruction = str(d.get("edit_instruction") or sp.get("default_prompt") or "").strip()
    return {
        "job_id": payload["job_id"],
        "selected_sponsor_id": sp.get("sponsor_id", ""),
        "brand_name": sp.get("brand_name", ""),
        "audience_match_reasoning": payload.get("audience_match_note", ""),
        "compliance": {
            "approved": bool(d.get("approved", False)),
            "brand_safety_score": int(max(0, min(100, int(d.get("brand_safety_score") or 0)))),
            "detected_risks": [str(x) for x in d.get("detected_risks") or []],
            "existing_competitor_logos": [str(x) for x in d.get("existing_competitor_logos") or []],
            "notes": f"[{model}] {d.get('compliance_notes', '')}",
        },
        "routing_pipeline": "gemini_omni_cloud",
        "placement_category": place,
        "adspot_start_sec": round(s0, 3),
        "adspot_end_sec": round(s1, 3),
        "total_duration_sec": round(s1 - s0, 3),
        "grounded_sam2_prompt": str(d.get("target") or sp.get("grounding_target_hint") or ""),
        "mask_bbox_norm": bbox,
        "vace_inpaint_prompt": instruction,
        "vace_negative_prompt": "",
        "editorial_reasoning": str(d.get("reasoning") or ""),
        "chunks_30s": _chunks(s0, s1, float(payload.get("chunk_size_sec") or 15.0)),
        "surface_placement": None,
        "planner_model": model,
    }


@_key_fallback
def edit_chunk(src_native: Path, out_mp4: Path, workdir: Path, instruction: str, brand_png: Optional[Path],
               progress: Optional[Callable[[str], None]] = None) -> tuple[Path, str]:
    """Edit one native-resolution chunk -> (edited mp4 at the chunk's size/fps/length, engine name)."""
    refs = [str(brand_png)] if brand_png and Path(brand_png).exists() else []
    if video_route() == "keyframe_bridge":
        from omni_video import render_omni_clip_edit

        out, driver = asyncio.run(render_omni_clip_edit(str(src_native), str(src_native), instruction, str(out_mp4),
                                                        str(workdir), refs=refs, progress_cb=progress))
        return Path(out), driver

    from omni_video import render_omni_video_edit

    out, driver = asyncio.run(render_omni_video_edit(str(src_native), str(src_native), instruction, str(out_mp4),
                                                     str(workdir), refs=refs, progress_cb=progress))
    return Path(out), driver


@_key_fallback
def final_qa(frame_jpg: Path, brand_name: str, instruction: str) -> Dict[str, Any]:
    from omni_video import neon_qa_frame

    return asyncio.run(neon_qa_frame(frame_jpg, instruction, brand_name=brand_name))
