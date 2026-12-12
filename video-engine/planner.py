"""Stage B (scene analysis on the gateway, CPU only) and the mapping of the heavy node's EditPlanJSON onto
our AnalysisReport (rules R1/R2). docs/PIPELINE.md §3-§5.

Analysis runs on the 720p proxy: same frames and timestamps as the native video (proxy.py), and every pixel
the planner returns is then in proxy pixels, which is what BBox uses.
"""
import base64
import dataclasses
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # repo root: shared/, adspot_finder.py

from shared.schemas import AnalysisReport, AudienceContext, BBox, EditTier, Segment, SponsorAsset
from slicer import FFMPEG, FFPROBE

# Radu's helpers find ffmpeg with shutil.which; the shell PATH may be stale (slicer resolves winget installs).
if Path(FFMPEG).parent != Path("."):
    os.environ["PATH"] = str(Path(FFMPEG).parent) + os.pathsep + os.environ.get("PATH", "")

from adspot_finder import (  # noqa: E402
    analyze_audio_timeline, build_continuous_scenes, choose_sample_interval, detect_scene_cuts,
    extract_single_frame, extract_subtitles, probe_video, render_storyboard_sheet, sample_visual_timeline)
from radu_heavy_node_16gb_vram.vlm_director import sample_candidate_frames  # noqa: E402

CHUNK_SEC = 15.0
ROUTE_TO_TIER = {
    "cotracker_2d_fast": EditTier.PLANAR,
    "wan21_vace_3d": EditTier.INPAINT,
    "object_compositor_3d": EditTier.OBJECT,
}
TIER_TO_ROUTE = {v: k for k, v in ROUTE_TO_TIER.items()}
# flat or label-critical placements go to the exact 2D route; generated content to Wan (D6)
PIPELINE_FOR_MODE = {"flat_signage": "cotracker_2d_fast", "apparel_logo": "cotracker_2d_fast",
                     "surface_object": "wan21_vace_3d", "background_store": "wan21_vace_3d"}


def _b64(p: Path) -> str:
    return base64.b64encode(p.read_bytes()).decode("ascii")


def build_plan_request(proxy: str, wd: Path, job_id: str, sponsor: SponsorAsset, audience: AudienceContext,
                       product_png: str | None) -> dict:
    """Stage B: scenes, storyboard, key frame (+ candidate frames for surface objects) -> §4.1 body."""
    wd.mkdir(parents=True, exist_ok=True)
    v = Path(proxy)
    meta = probe_video(v, FFPROBE)
    audio_bins, silences = analyze_audio_timeline(v, meta, FFMPEG)
    cuts = detect_scene_cuts(v, FFMPEG)
    samples = sample_visual_timeline(v, FFMPEG, interval_sec=choose_sample_interval(meta.duration), keep_thumbs=True)
    scenes = build_continuous_scenes(meta, cuts, samples, audio_bins, extract_subtitles(v, meta, FFMPEG))
    storyboard = render_storyboard_sheet(samples, cuts, silences, wd / "storyboard.jpg", title=f"Job {job_id}")
    best = max(scenes, key=lambda s: s.suitability_score) if scenes else None
    key_t = round((best.start_sec + best.end_sec) / 2 if best else meta.duration / 2, 2)
    key_frame = extract_single_frame(FFMPEG, v, key_t, wd / "key_frame.jpg")
    candidates = []
    if sponsor.placement_mode == "surface_object":
        candidates = [{"frame_index": int(c["frame_index"]), "time_sec": float(c["time_sec"]),
                       "jpeg_b64": _b64(Path(c["path"]))}
                      for c in sample_candidate_frames(v, wd / "candidates", cuts=cuts, max_candidates=16)]
    return {
        "job_id": job_id,
        "video_summary": dataclasses.asdict(meta),
        "scenes_summary": [dataclasses.asdict(s) for s in scenes],
        "sponsor": dataclasses.asdict(sponsor),
        "audience": dataclasses.asdict(audience),
        "audience_match_note": "",
        "adspot_duration": "auto",
        "chunk_size_sec": CHUNK_SEC,
        "storyboard_jpeg_b64": _b64(storyboard) if storyboard else "",
        "key_frame_jpeg_b64": _b64(key_frame),
        "key_frame_time_sec": key_t,
        "candidate_frames": candidates,
        "reference_image_png_b64": _b64(Path(product_png)) if product_png and Path(product_png).exists() else "",
    }


def norm_to_bbox(box: list[float], pw: int, ph: int) -> BBox | None:
    """R1: [x1, y1, x2, y2] in 0..1 -> proxy-pixel BBox (None if it collapses below 4x4 px)."""
    x1, y1, x2, y2 = (min(max(float(c), 0.0), 1.0) for c in box)
    x, y = round(x1 * pw), round(y1 * ph)
    w, h = round(x2 * pw) - x, round(y2 * ph) - y
    return BBox(x=x, y=y, w=w, h=h) if w >= 4 and h >= 4 else None


def plan_to_analysis(plan: dict, pw: int, ph: int, duration: float) -> dict:
    """R2: EditPlanJSON -> AnalysisReport (the shape the frontend reads) + the raw plan under 'plan'."""
    c = plan["compliance"]
    segments = []
    bbox = norm_to_bbox(plan["mask_bbox_norm"], pw, ph)
    sp = plan.get("surface_placement")
    if bbox is None and sp and sp.get("base_xy") and sp.get("height_px"):
        h_px = max(16, round(float(sp["height_px"])))
        w_px = max(16, round(h_px * 0.55))
        bx = min(max(round(float(sp["base_xy"][0]) - w_px / 2), 0), max(0, pw - w_px))
        by = min(max(round(float(sp["base_xy"][1]) - h_px), 0), max(0, ph - h_px))
        bbox = BBox(x=bx, y=by, w=min(w_px, pw - bx), h=min(h_px, ph - by))
    start, end = float(plan["adspot_start_sec"]), min(float(plan["adspot_end_sec"]), duration)
    if bbox and end > start:
        segments.append(Segment(
            start_sec=start, end_sec=end, label=plan.get("grounded_sam2_prompt") or "ad spot", bbox=bbox,
            suggested_tier=ROUTE_TO_TIER.get(plan.get("routing_pipeline"), EditTier.INPAINT),
            confidence=min(max(c.get("brand_safety_score", 0) / 100, 0.0), 1.0)))
    report = AnalysisReport(compliant=bool(c["approved"]),
                            issues=list(c.get("detected_risks", [])) + list(c.get("existing_competitor_logos", [])),
                            segments=segments, proxy_width=pw, proxy_height=ph, duration_sec=duration)
    return {**report.model_dump(mode="json"), "plan": plan}


if __name__ == "__main__":  # self-check of the R1/R2 mappings
    assert norm_to_bbox([0.5, 0.25, 0.75, 0.5], 1280, 720) == BBox(x=640, y=180, w=320, h=180)
    assert norm_to_bbox([-1, 0, 2, 1.5], 100, 50) == BBox(x=0, y=0, w=100, h=50)
    assert norm_to_bbox([0.5, 0.5, 0.501, 0.9], 1280, 720) is None
    p = {"compliance": {"approved": False, "brand_safety_score": 40, "detected_risks": ["r"],
                        "existing_competitor_logos": ["c"]}, "mask_bbox_norm": [0.1, 0.1, 0.3, 0.3],
         "adspot_start_sec": 1.0, "adspot_end_sec": 99.0, "routing_pipeline": "cotracker_2d_fast",
         "grounded_sam2_prompt": "desk"}
    a = plan_to_analysis(p, 1280, 720, 10.0)
    assert not a["compliant"] and a["issues"] == ["r", "c"] and a["plan"] is p
    assert a["segments"][0]["end_sec"] == 10.0 and a["segments"][0]["suggested_tier"] == "tier1_planar"
    print("planner self-check ok")
