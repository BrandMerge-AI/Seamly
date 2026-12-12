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
from typing import Any, Dict, List, Optional

from adspot_finder import LMStudioClient, sanitize_bbox, slice_span_into_iterative_chunks
from radu_heavy_node_16gb_vram.vram_guard import load_lm_studio_model_on_gpu
from shared.schemas import (
    AudienceContext,
    ComplianceReport,
    EditPlanJSON,
    FinalQAReport,
    MacroChunk30s,
    SponsorAsset,
    SubWindow5s,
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
        self.client = LMStudioClient(base_url=lm_studio_url, timeout=240)
        self.preferred_model = preferred_model

    def _pick_model(self, prefer_vision_for_qa: bool = False) -> tuple[str, bool]:
        model_id, is_vlm = self._pick_model_id(prefer_vision_for_qa)
        state = next((m.get("state") for m in self.client.list_models_detailed() if m.get("id") == model_id), "")
        if state != "loaded" and not load_lm_studio_model_on_gpu(model_id):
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
    ) -> EditPlanJSON:
        # The mask box must come from a model that can see the frames; a text-only model guesses blindly.
        model_id, is_vlm = self._pick_model(prefer_vision_for_qa=True)
        vid_dur = float(video_summary.get("duration", 30.0))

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
            f"grounding_hint='{sponsor.grounding_target_hint}', brief='{sponsor.default_prompt}'\n"
            f"REQUESTED ADSPOT DURATION: {requested_duration} (chunk_size={chunk_size_sec}s)\n\n"
            f"CONTINUOUS SCENES:\n{scenes_summary}"
        )

        imgs = [p for p in (storyboard_temp_path, key_frame_path) if p] if is_vlm else []
        imgs = imgs or None
        if key_frame_path and key_frame_time_sec is not None:
            user_prompt += f"\n\nLAST IMAGE = full frame at {key_frame_time_sec}s (use it for mask_bbox_norm)."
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
        if aspect and str(res.get("placement_category") or sponsor.placement_mode) == "surface_object":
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
            placement_category=str(res.get("placement_category") or sponsor.placement_mode),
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
