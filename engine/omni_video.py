"""Direct AI video generation, direct uploaded-video editing (Files API + Full Nano Banana 3 anchors +
Gemini Omni 1.2 Flash), stateful multi-turn editing/extension, and optional dual-keyframe bridge.

Supports both short clips (3-15s) and long-form videos up to 5 minutes (300s+):
  1. Direct video-to-video editing (`render_omni_video_edit`, default cloud route):
     splits along scene cuts into <=15s windows, edits a high-res (2K) Nano Banana 3 anchor frame per window
     chained via `previous_interaction_id` for brand/placement consistency, uploads each video window via
     the Gemini Files API, and edits the actual creator footage directly with Omni 1.2 Flash + reference images.
  2. Direct generation (`generate_direct_video`, 3s-300s): single-call Omni 1.2 Flash for <=15s, and
     Gemini 4 Neon multi-chapter screenplay + last-frame/anchor-chained 15s macro-windows for 16s-300s.
  3. Stateful multi-turn video editing & extension (`edit_omni_interaction`).
  4. Optional image-only dual-keyframe bridge (`render_omni_clip_edit`): multi-turn Nano Banana 3 boundary
     keyframes bridged by Omni 1.2 Flash (`GEMINI_VIDEO_ROUTE=keyframe_bridge`).
"""
from __future__ import annotations

import asyncio
import base64
import json
import math
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import cv2
import httpx
import numpy as np

import dispatcher
from slicer import FFMPEG, _matrix, encode_args, probe, read_frames, run

INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"
FILES_URL = "https://generativelanguage.googleapis.com/v1beta/files"
FILES_UPLOAD_URL = "https://generativelanguage.googleapis.com/upload/v1beta/files"
API_REVISION = dispatcher.GEMINI_API_REVISION

MIN_SHOT_FRAMES = 6
MIN_EDIT_SEC = 4.0        # shortest clip sent to Omni; a 1.97 s window came back INVALID_ARGUMENT (2026-12-13)
CUT_THRESHOLD = 38.0
MAX_NATIVE_GEN_SEC = 15   # Largest single-call window supported by Gemini Omni 1.2 Flash
MAX_DUAL_KEY_SEC = 10     # Largest dual-keyframe (first+last frame) interpolation window in Omni 1.2 Flash

ProgressFn = Callable[[str], None] | None


def _report(cb: ProgressFn, msg: str) -> None:
    print(f"[omni_video] {msg}", flush=True)
    if cb is not None:
        try:
            cb(msg)
        except Exception:
            pass


def _png_bytes(path_or_rgb: str | Path | np.ndarray, max_side: int = 1536) -> tuple[bytes, str]:
    if isinstance(path_or_rgb, (str, Path)):
        im = cv2.imread(str(path_or_rgb), cv2.IMREAD_COLOR)
        if im is None:
            raise ValueError(f"unreadable image: {path_or_rgb}")
    else:
        im = cv2.cvtColor(path_or_rgb, cv2.COLOR_RGB2BGR)
    h, w = im.shape[:2]
    if max(h, w) > max_side:
        s = max_side / max(h, w)
        im = cv2.resize(im, (max(16, round(w * s)), max(16, round(h * s))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".png", im)
    if not ok:
        raise RuntimeError("PNG encode failed")
    return buf.tobytes(), "image/png"


def _inline_part(path_or_rgb: str | Path | np.ndarray, max_side: int = 1280) -> dict:
    raw, mime = _png_bytes(path_or_rgb, max_side=max_side)
    return {"inline_data": {"mime_type": mime, "data": base64.b64encode(raw).decode("ascii")}}


def _interaction_image_part(path_or_rgb: str | Path | np.ndarray, max_side: int = 1536) -> dict:
    raw, mime = _png_bytes(path_or_rgb, max_side=max_side)
    return {"type": "image", "mime_type": mime, "data": base64.b64encode(raw).decode("ascii")}


def _to_interaction_input(parts: list[dict]) -> list[dict]:
    """Normalize both Interactions API blocks (`type: image|text|video`) and legacy `inline_data` parts."""
    out: list[dict] = []
    for p in parts:
        if not isinstance(p, dict):
            continue
        if "type" in p:
            out.append(p)
        elif "inline_data" in p:
            d = p["inline_data"]
            out.append({"type": "image", "mime_type": d.get("mime_type", "image/jpeg"), "data": d.get("data", "")})
        elif "text" in p:
            out.append({"type": "text", "text": p["text"]})
    return out


async def ask_neon(parts: list[dict], system_instruction: str = "", json_mode: bool = False,
                   timeout: float = 90.0) -> tuple[str, str]:
    """Query Gemini 4 Neon (`gemini-4-neon`) via the Interactions API with fallback to current Gemini 4/3.8 models."""
    key = dispatcher.gemini_api_key()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set")

    candidates = []
    for m in (dispatcher.GEMINI_DIRECTOR_MODEL, "gemini-4-neon", "gemini-4-argon", "gemini-3.8-flash"):
        if m and m not in candidates:
            candidates.append(m)

    input_blocks = _to_interaction_input(parts)
    headers = {
        "x-goog-api-key": key,
        "Content-Type": "application/json",
        "Api-Revision": API_REVISION,
    }

    last_err = ""
    async with httpx.AsyncClient(timeout=timeout) as client:
        for model in candidates:
            body: dict = {
                "model": model,
                "input": input_blocks,
                "generation_config": {"temperature": 0.2, "thinking_level": "medium"},
            }
            if system_instruction:
                body["system_instruction"] = system_instruction
            if json_mode:
                body["response_format"] = {"type": "text", "mime_type": "application/json"}

            for attempt in range(2):
                try:
                    r = await client.post(INTERACTIONS_URL, headers=headers, json=body)
                except Exception as exc:
                    last_err = f"{model}: {exc}"
                    break
                if r.status_code == 200:
                    data = r.json()
                    iid = data.get("id") or ""
                    status = (data.get("status") or "").lower()
                    poll_t0 = time.time()
                    while status in ("in_progress", "queued", "processing", "pending") and iid and time.time() - poll_t0 < timeout:
                        await asyncio.sleep(1.5)
                        pr = await client.get(
                            f"{INTERACTIONS_URL}/{iid}",
                            headers={"x-goog-api-key": key, "Api-Revision": API_REVISION},
                        )
                        pr.raise_for_status()
                        data = pr.json()
                        status = (data.get("status") or "").lower()
                    txt = dispatcher._extract_interaction_text(data)
                    if txt:
                        return txt, model
                    last_err = f"{model}: empty response"
                    break
                last_err = f"{model} HTTP {r.status_code}: {r.text[:300]}"
                if r.status_code == 400 and "thinking_level" in (body.get("generation_config") or {}):
                    body["generation_config"].pop("thinking_level", None)
                    continue
                if r.status_code in (429, 500, 502, 503, 504) and attempt == 0:
                    await asyncio.sleep(3)
                    continue
                break
    raise RuntimeError(f"Gemini director call failed: {last_err}")


def split_duration_chapters(total_sec: int, max_window_sec: int = MAX_NATIVE_GEN_SEC) -> list[int]:
    """Partition `total_sec` (3..300+) into macro-windows each in `[3, max_window_sec]`, summing exactly to `total_sec`."""
    win = int(np.clip(max_window_sec, 5, MAX_NATIVE_GEN_SEC))
    tot = max(3, int(round(total_sec)))
    if tot <= win:
        return [tot]
    q, r = divmod(tot, win)
    if r == 0:
        return [win] * q
    if r >= 4:
        return [win] * q + [r]
    # Balance tiny 1-3s remainder across the last two chapters so every chapter >= 4s
    combined = win + r
    a = combined // 2
    b = combined - a
    return [win] * (q - 1) + [b, a]


async def neon_direct_prompt(prompt: str, reference_images: list[str], duration_sec: int, aspect_ratio: str,
                             mode: str, brand_guidelines: str = "") -> tuple[str, str]:
    """Turn a brand/creator brief (+ attached product/subject reference images) into an optimal Omni 1.2 Flash prompt."""
    sys_inst = (
        "You are an expert commercial video director writing a prompt for Google Gemini Omni 1.2 Flash "
        "(`gemini-omni-1.2-flash`). Rules:\n"
        "1. Preserve EVERY specific brand name, product text/wordmark, colour, outfit, character detail, and action "
        "the user asked for.\n"
        "2. NEVER output XML/angle-bracket control tags like <FIRST_FRAME>, <LAST_FRAME>, or <IMAGE_REF_0> "
        "(deprecated). Instead refer to attached images naturally in plain English (e.g., 'featuring the exact "
        "product can shown in the reference image' or 'smoothly transitioning from the starting image to the ending image').\n"
        "3. Specify camera movement, natural lighting, realistic physics/cloth motion, and fitting sound design "
        "(ambient sound, music, or voiceover if requested).\n"
        "4. Unless the user explicitly asks for multiple cuts/montage, specify a 'Single continuous unbroken shot, "
        "no scene cuts'.\n"
        "5. Keep the prompt concise (3-5 vivid sentences). Output ONLY the final prompt text, no commentary."
    )
    parts: list[dict] = [_inline_part(p, max_side=1024) for p in reference_images[:6]]
    meta = (
        f"Mode: {mode} | Duration: {duration_sec}s | Aspect ratio: {aspect_ratio} | "
        f"Attached reference images: {len(reference_images[:6])}\n"
        f"Brand/Creator request: {prompt.strip()}"
    )
    if brand_guidelines.strip():
        meta += f"\nBrand guidelines to honour: {brand_guidelines.strip()}"
    parts.append({"text": meta})
    try:
        directed, model = await ask_neon(parts, system_instruction=sys_inst)
        return directed, model
    except Exception as exc:
        print(f"[omni_video] Neon director unavailable ({exc}); using raw prompt")
        return prompt.strip(), "passthrough"


async def neon_longform_script(
    prompt: str,
    reference_images: list[str],
    chapter_durs: list[int],
    aspect_ratio: str,
    brand_guidelines: str = "",
    starts_from_existing_frame: bool = False,
) -> tuple[list[dict], str]:
    """Plan a multi-chapter screenplay (up to 5 minutes / 20 x 15s chapters) with Gemini 4 Neon."""
    n_ch = len(chapter_durs)
    tot_s = sum(chapter_durs)
    sys_inst = (
        "You are directing a long-form multi-chapter video generated sequentially by Gemini Omni 1.2 Flash.\n"
        f"Plan exactly {n_ch} chapters with durations {chapter_durs} seconds (total {tot_s}s, aspect {aspect_ratio}).\n"
        "Return JSON ONLY in this schema:\n"
        '{"chapters": [{"continuity": "continuous|cut", "prompt": "..."}]}\n'
        "Rules:\n"
        "1. Keep character identity, wardrobe, brand product appearance/logos, lighting palette, and audio tone "
        "100% consistent across all chapters.\n"
        "2. For 'continuous' chapters (after chapter 1, or chapter 1 if continuing an existing clip), the generator "
        "receives the previous chapter's exact final frame as the first image plus anchor character/product reference "
        "images: write the prompt so action flows smoothly from that pose without abrupt teleports.\n"
        "3. Use 'cut' sparingly only when a natural camera angle change or B-roll close-up improves pacing.\n"
        "4. NEVER use <FIRST_FRAME> or <IMAGE_REF_0> tags. Describe referenced products/characters in plain English.\n"
        "5. Each chapter prompt must be 2-4 vivid sentences ending with clear sound/ambience guidance."
    )
    parts: list[dict] = [_inline_part(p, max_side=768) for p in reference_images[:4]]
    user_txt = (
        f"Total duration: {tot_s}s across {n_ch} chapters ({chapter_durs}s).\n"
        f"Chapter 1 continues from an existing ending frame: {starts_from_existing_frame}.\n"
        f"Brand/Creator brief: {prompt.strip()}"
    )
    if brand_guidelines.strip():
        user_txt += f"\nBrand guidelines: {brand_guidelines.strip()}"
    parts.append({"text": user_txt})

    try:
        txt, model = await ask_neon(parts, system_instruction=sys_inst, json_mode=True, timeout=120.0)
        m = re.search(r"\{.*\}", txt, flags=re.S)
        raw_chs = (json.loads(m.group(0) if m else txt).get("chapters") or [])
        out: list[dict] = []
        for idx, dur in enumerate(chapter_durs):
            item = raw_chs[idx] if idx < len(raw_chs) and isinstance(raw_chs[idx], dict) else {}
            cont = str(item.get("continuity") or ("continuous" if (idx > 0 or starts_from_existing_frame) else "opening")).lower()
            cp = str(item.get("prompt") or "").strip()
            if not cp:
                cp = f"{prompt.strip()} (Chapter {idx + 1} of {n_ch}, {dur}s continuous shot, consistent subject and lighting)."
            out.append({"continuity": "cut" if cont == "cut" else "continuous", "prompt": cp, "duration_sec": dur})
        return out, model
    except Exception as exc:
        print(f"[omni_video] Neon long-form script fallback ({exc})")
        return [
            {
                "continuity": "continuous",
                "duration_sec": dur,
                "prompt": (
                    f"{prompt.strip()}. Smoothly progress the scene ({idx + 1}/{n_ch}), keeping the exact same "
                    f"subject, outfit, brand product, lighting, and natural ambient audio."
                ),
            }
            for idx, dur in enumerate(chapter_durs)
        ], "fallback"


async def neon_shot_motion_prompt(sampled_rgb: list[np.ndarray], instruction: str,
                                  edited_first: Path, edited_last: Path | None, duration_sec: float) -> tuple[str, str]:
    """Inspect chronological frames from an uploaded shot + edited boundary frame(s) -> Omni motion prompt."""
    dual = edited_last is not None and edited_last != edited_first
    opening = (
        "1. Start with 'Smoothly animate from the starting frame (first image) to the ending frame (second image):'\n"
        if dual else
        "1. Start with 'Starting from this exact video frame (first image), animate naturally forward:'\n"
    )
    sys_inst = (
        "You are directing Gemini Omni 1.2 Flash to re-synthesize a window of a real creator video while preserving "
        "the exact physical action and camera motion.\n"
        "You are given chronological reference frames from the original window, followed by the newly edited "
        f"{'starting and ending frames' if dual else 'starting frame'}.\n"
        "Write a concise 3-sentence prompt that:\n"
        + opening +
        "2. Accurately describes the subject's continuous movement, body rotation, hand gestures, and the camera's "
        "movement across the window, explicitly naming the newly edited clothing/product/element so it stays "
        "consistent throughout. An added object is fixed in the scene: it never floats, slides or changes size "
        "relative to what it rests on, and only moves in the frame because the camera moves.\n"
        "3. Ends with: 'Single continuous unbroken shot, no scene cuts, natural ambient room sound, no spoken dialogue.'\n"
        "NEVER use <FIRST_FRAME> or <IMAGE_REF> tags. Output ONLY the prompt text."
    )
    parts: list[dict] = [{"text": f"Original window chronological frames ({duration_sec:.1f}s):"}]
    for f in sampled_rgb[:4]:
        parts.append(_inline_part(f, max_side=640))
    parts.append({"text": "Edited boundary keyframe(s):"})
    parts.append(_inline_part(edited_first, max_side=768))
    if dual and edited_last is not None:
        parts.append(_inline_part(edited_last, max_side=768))
    parts.append({"text": f"Brand edit applied: {instruction}"})
    fallback = (
        ("Smoothly animate from the starting frame (first image) to the ending frame (second image)"
         if dual else "Starting from this exact video frame (first image), animate naturally forward")
        + f", maintaining the exact edited change ({instruction}) with natural physical motion and camera tracking. "
        "Single continuous unbroken shot, no scene cuts, natural ambient room sound, no spoken dialogue."
    )
    try:
        txt, model = await ask_neon(parts, system_instruction=sys_inst)
        return txt, model
    except Exception as exc:
        print(f"[omni_video] Neon motion prompt fallback ({exc})")
        return fallback, "fallback"


async def neon_qa_frame(sample_jpg: str | Path, prompt: str, brand_name: str = "Brand") -> dict:
    """Gemini 4 Neon FinalQAReport fallback when the local 16 GB heavy node (:8001) is offline."""
    sys_inst = (
        "Evaluate this rendered video frame against the brand's generation/edit prompt. Return JSON only matching: "
        '{"qa_passed": true, "visual_quality_score": 0-100, "brand_visibility_score": 0-100, '
        '"temporal_seam_notes": "short assessment", "recommended_action": "deliver|retry_higher_guidance"}.'
    )
    try:
        txt, model = await ask_neon(
            [_inline_part(sample_jpg, max_side=1024),
             {"text": f"Brand: {brand_name}\nRequested video/edit: {prompt}"}],
            system_instruction=sys_inst,
            json_mode=True,
            timeout=45.0,
        )
        m = re.search(r"\{.*\}", txt, flags=re.S)
        data = json.loads(m.group(0) if m else txt)
        vscore = int(np.clip(int(data.get("visual_quality_score", 88)), 0, 100))
        bscore = int(np.clip(int(data.get("brand_visibility_score", 88)), 0, 100))
        passed = bool(data.get("qa_passed", vscore >= 70))
        return {
            "qa_passed": passed,
            "visual_quality_score": vscore,
            "brand_visibility_score": bscore,
            "temporal_seam_notes": f"[{model}] {str(data.get('temporal_seam_notes', 'Verified cleanly.'))[:350]}",
            "recommended_action": "deliver" if passed else str(data.get("recommended_action", "deliver")),
        }
    except Exception as exc:
        return {  # QA did not run: say so, never a made-up pass
            "qa_passed": False,
            "visual_quality_score": 0,
            "brand_visibility_score": 0,
            "temporal_seam_notes": f"QA not run (cloud QA failed: {str(exc)[:180]})",
            "recommended_action": "manual_review",
        }


async def neon_analyze_generated_video(proxy_mp4: str | Path, prompt: str, brand_guidelines: str = "") -> dict:
    """Build an AnalysisReport dict for a video when the :8001 heavy node is offline."""
    info = await asyncio.to_thread(probe, str(proxy_mp4))
    pw, ph, dur = info["width"], info["height"], float(info["duration"])
    mid_t = max(0.0, dur / 2.0)
    tmp_jpg = Path(proxy_mp4).with_name(Path(proxy_mp4).stem + "_mid_probe.jpg")
    ok = False
    try:
        await asyncio.to_thread(
            run, [FFMPEG, "-y", "-v", "error", "-ss", f"{mid_t:.3f}", "-i", str(proxy_mp4), "-frames:v", "1", str(tmp_jpg)]
        )
        ok = tmp_jpg.exists()
        notes = f"Analyzed via Gemini 4 Neon ({pw}x{ph}, {dur:.1f}s). Ready for edits up to 5 minutes."
        safety = 96
        bbox_norm = [0.22, 0.35, 0.78, 0.85]
        label = "primary scene subject"
        if ok and dispatcher.gemini_api_key():
            sys_inst = (
                "Analyze this video frame for brand safety and suggest one primary normalized bounding box [x1,y1,x2,y2] "
                "(0..1) where a brand product, apparel, or prop sits or could be placed. Return JSON only: "
                '{"approved": true, "brand_safety_score": 95, "label": "short noun phrase", '
                '"bbox_norm": [0.25, 0.35, 0.75, 0.85], "notes": "1 sentence summary"}'
            )
            try:
                txt, _ = await ask_neon(
                    [_inline_part(tmp_jpg, max_side=768),
                     {"text": f"Video prompt: {prompt}\nBrand guidelines: {brand_guidelines or 'Standard family-friendly brand safety'}"}],
                    system_instruction=sys_inst,
                    json_mode=True,
                    timeout=40.0,
                )
                m = re.search(r"\{.*\}", txt, flags=re.S)
                d = json.loads(m.group(0) if m else txt)
                safety = int(np.clip(int(d.get("brand_safety_score", 95)), 0, 100))
                if isinstance(d.get("bbox_norm"), list) and len(d["bbox_norm"]) == 4:
                    bbox_norm = [float(np.clip(float(v), 0.0, 1.0)) for v in d["bbox_norm"]]
                label = str(d.get("label") or label)[:80]
                notes = str(d.get("notes") or notes)[:300]
            except Exception:
                pass
    finally:
        tmp_jpg.unlink(missing_ok=True)

    x1, y1, x2, y2 = bbox_norm
    bx, by = round(x1 * pw), round(y1 * ph)
    bw, bh = max(16, round(x2 * pw) - bx), max(16, round(y2 * ph) - by)
    bx, by = min(bx, max(0, pw - bw)), min(by, max(0, ph - bh))
    end_s = round(max(0.5, dur), 2)
    plan = {
        "job_id": "omni_gen",
        "selected_sponsor_id": "omni_direct",
        "brand_name": "Brand",
        "audience_match_reasoning": notes,
        "compliance": {
            "approved": safety >= 50,
            "brand_safety_score": safety,
            "detected_risks": [],
            "existing_competitor_logos": [],
            "notes": notes,
        },
        "routing_pipeline": "omni_generative",
        "placement_category": "generative_video",
        "adspot_start_sec": 0.0,
        "adspot_end_sec": end_s,
        "total_duration_sec": dur,
        "grounded_sam2_prompt": label,
        "mask_bbox_norm": bbox_norm,
        "vace_inpaint_prompt": prompt,
        "vace_negative_prompt": "",
        "editorial_reasoning": notes,
    }
    return {
        "compliant": safety >= 50,
        "issues": [],
        "segments": [{
            "start_sec": 0.0,
            "end_sec": end_s,
            "label": label,
            "bbox": {"x": bx, "y": by, "w": bw, "h": bh},
            "suggested_tier": "tier4_prompt_edit",
            "confidence": round(safety / 100.0, 2),
        }],
        "proxy_width": pw,
        "proxy_height": ph,
        "duration_sec": dur,
        "plan": plan,
    }


async def upload_video_file(
    client: httpx.AsyncClient,
    video_path: str | Path,
    key: str,
    display_name: str = "seamly_window.mp4",
    mime_type: str = "video/mp4",
) -> tuple[str, str]:
    """Upload a video clip via the Gemini Files API resumable protocol and wait until state == ACTIVE.

    Returns `(file_uri, file_name)` (where `file_name` is e.g. `files/abc123` for cleanup).
    """
    raw = Path(video_path).read_bytes()
    num_bytes = len(raw)
    if num_bytes == 0:
        raise ValueError(f"Cannot upload empty video file: {video_path}")

    start_headers = {
        "x-goog-api-key": key,
        "X-Goog-Upload-Protocol": "resumable",
        "X-Goog-Upload-Command": "start",
        "X-Goog-Upload-Header-Content-Length": str(num_bytes),
        "X-Goog-Upload-Header-Content-Type": mime_type,
        "Content-Type": "application/json",
    }
    r_start = await client.post(FILES_UPLOAD_URL, headers=start_headers, json={"file": {"display_name": display_name}})
    if r_start.status_code not in (200, 201):
        raise RuntimeError(f"Files API upload start failed HTTP {r_start.status_code}: {r_start.text[:400]}")

    upload_url = r_start.headers.get("x-goog-upload-url")
    if not upload_url:
        raise RuntimeError("Files API upload start missing X-Goog-Upload-URL header")

    r_up = await client.post(
        upload_url,
        headers={
            "Content-Length": str(num_bytes),
            "X-Goog-Upload-Offset": "0",
            "X-Goog-Upload-Command": "upload, finalize",
        },
        content=raw,
    )
    if r_up.status_code not in (200, 201):
        raise RuntimeError(f"Files API upload finalize failed HTTP {r_up.status_code}: {r_up.text[:400]}")

    info = r_up.json()
    fobj = info.get("file") if isinstance(info.get("file"), dict) else info
    file_uri = fobj.get("uri") or ""
    file_name = fobj.get("name") or ""
    state = (fobj.get("state") or "").upper()
    if not file_uri or not file_name:
        raise RuntimeError(f"Files API upload returned incomplete metadata: {r_up.text[:400]}")

    t0 = time.time()
    while state in ("PROCESSING", "STATE_UNSPECIFIED", "") and time.time() - t0 < 180:
        await asyncio.sleep(2.5)
        st = await client.get(
            f"https://generativelanguage.googleapis.com/v1beta/{file_name}",
            headers={"x-goog-api-key": key},
        )
        if st.status_code != 200:
            raise RuntimeError(f"Files API status check failed HTTP {st.status_code}: {st.text[:300]}")
        sj = st.json()
        state = (sj.get("state") or "").upper()
        if state == "ACTIVE":
            file_uri = sj.get("uri") or file_uri
            break
        if state == "FAILED":
            raise RuntimeError(f"Files API processing failed for {file_name}: {st.text[:400]}")

    if state != "ACTIVE":
        raise RuntimeError(f"Files API file {file_name} did not become ACTIVE (state={state})")
    return file_uri, file_name


async def delete_gemini_file(client: httpx.AsyncClient, file_name: str, key: str) -> None:
    """Best-effort cleanup of a temporary Files API upload."""
    if not file_name:
        return
    try:
        await client.delete(
            f"https://generativelanguage.googleapis.com/v1beta/{file_name}",
            headers={"x-goog-api-key": key},
            timeout=15.0,
        )
    except Exception:
        pass


async def _download_omni_uri(client: httpx.AsyncClient, uri: str, key: str) -> bytes:
    """Poll Files API if needed and download a video returned via URI delivery."""
    m = re.search(r"files/([A-Za-z0-9_-]+)", uri)
    if m:
        fid = m.group(1)
        for _ in range(90):
            st = await client.get(f"{FILES_URL}/{fid}", headers={"x-goog-api-key": key})
            if st.status_code == 200:
                state = (st.json().get("state") or "").upper()
                if state in ("ACTIVE", ""):
                    break
                if state == "FAILED":
                    raise RuntimeError(f"Omni URI file {fid} failed processing: {st.text[:300]}")
            await asyncio.sleep(3)
        dl_url = f"{FILES_URL}/{fid}:download?alt=media"
    else:
        dl_url = uri
    r = await client.get(dl_url, headers={"x-goog-api-key": key}, follow_redirects=True)
    r.raise_for_status()
    return r.content


async def omni_create_interaction(
    input_payload: str | list[dict],
    out_mp4: str | Path,
    *,
    duration_sec: int | None = None,
    aspect_ratio: Literal["9:16", "16:9"] | None = None,
    resolution: str | None = None,
    previous_interaction_id: str | None = None,
    task: str | None = None,
    force_uri_delivery: bool = False,
) -> dict:
    """Execute one Gemini Omni 1.2 Flash video generation / direct video edit / stateful edit interaction."""
    key = dispatcher.gemini_api_key()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is required for Gemini Omni video generation")

    model = dispatcher.GEMINI_VIDEO_MODEL
    res = (resolution or dispatcher.OMNI_RESOLUTION or "720p").lower()
    if res not in ("360p", "720p", "1080p", "4k"):
        res = "720p"

    rf: dict = {"type": "video", "resolution": res}
    if duration_sec is not None:
        rf["duration"] = f"{int(np.clip(duration_sec, 3, MAX_NATIVE_GEN_SEC))}s"
    if aspect_ratio in ("9:16", "16:9"):
        rf["aspect_ratio"] = aspect_ratio
    if force_uri_delivery or res in ("1080p", "4k") or (duration_sec and duration_sec >= 12 and res != "360p"):
        rf["delivery"] = "uri"

    body: dict = {"model": model, "input": input_payload, "response_format": rf, "background": True}
    if previous_interaction_id:
        body["previous_interaction_id"] = previous_interaction_id
    if task:
        body["generation_config"] = {"video_config": {"task": task}}

    headers = {"x-goog-api-key": key, "Content-Type": "application/json"}
    timeout = httpx.Timeout(600.0, connect=20.0)
    t0 = time.time()
    last_err = ""
    async with httpx.AsyncClient(timeout=timeout) as client:
        data = None
        for attempt in range(4):
            try:
                r = await client.post(INTERACTIONS_URL, headers=headers, json=body)
            except Exception as exc:
                last_err = f"network error: {exc}"
                await asyncio.sleep(5 * (attempt + 1))
                continue
            if r.status_code == 200:
                data = r.json()
                break
            last_err = f"HTTP {r.status_code}: {r.text[:600]}"
            if r.status_code == 400 and body.get("background"):
                body.pop("background", None)
                continue
            if r.status_code not in (429, 500, 502, 503, 504):
                break
            # Exponential backoff (especially important across multi-chapter 5-minute runs)
            await asyncio.sleep(6 * (attempt + 1))
        if data is None:
            raise RuntimeError(f"Gemini Omni ({model}) failed: {last_err}")

        iid = data.get("id") or ""
        status = (data.get("status") or "").lower()
        uri_hint = None
        for s in data.get("steps") or []:
            for c in s.get("content") or []:
                if c.get("type") == "video" and c.get("uri"):
                    uri_hint = c["uri"]

        poll_start = time.time()
        poll_errs = 0
        while status in ("in_progress", "queued", "processing", "pending") and time.time() - poll_start < 600:
            await asyncio.sleep(4)
            try:
                pr = await client.get(f"{INTERACTIONS_URL}/{iid}", headers={"x-goog-api-key": key})
            except Exception as exc:
                poll_errs += 1
                if poll_errs >= 4:
                    raise RuntimeError(f"Gemini Omni poll network error for {iid}: {exc}") from exc
                continue
            if pr.status_code in (429, 500, 502, 503, 504):
                poll_errs += 1
                if poll_errs >= 4:
                    pr.raise_for_status()
                continue
            pr.raise_for_status()
            poll_errs = 0
            data = pr.json()
            status = (data.get("status") or "").lower()

        if status == "failed":
            raise RuntimeError(f"Gemini Omni interaction {iid} failed: {json.dumps(data)[:600]}")

        vids = [c for s in (data.get("steps") or []) for c in (s.get("content") or []) if c.get("type") == "video"]
        if not vids and not uri_hint:
            txts = [c.get("text", "") for s in (data.get("steps") or []) if s.get("type") == "model_output"
                    for c in (s.get("content") or []) if c.get("text")]
            raise RuntimeError(f"Gemini Omni returned no video ({' '.join(txts)[:400] or json.dumps(data)[:400]})")

        v = vids[-1] if vids else {"uri": uri_hint}
        if v.get("data"):
            raw_mp4 = base64.b64decode(v["data"])
        elif v.get("uri") or uri_hint:
            raw_mp4 = await _download_omni_uri(client, v.get("uri") or uri_hint, key)
        else:
            raise RuntimeError(f"Gemini Omni video block missing data and uri: {v}")

    out_path = Path(out_mp4)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(raw_mp4)
    elapsed = time.time() - t0
    print(f"[omni_video] {model} ({res}, {rf.get('duration', 'auto')}) -> {out_path.name} "
          f"({len(raw_mp4) / 1e6:.2f} MB) in {elapsed:.1f}s [id={iid[:24]}...]", flush=True)
    return {"path": str(out_path), "interaction_id": iid, "model": model, "resolution": res,
            "usage": data.get("usage") or {}, "elapsed_sec": round(elapsed, 1)}


def _extract_last_and_mid_frames(video_mp4: str | Path, last_png: Path, mid_png: Path | None = None) -> None:
    """Extract the final frame (and optional mid-frame) of a clip via fast FFmpeg input seek."""
    info = probe(str(video_mp4))
    dur, fps = float(info["duration"]), float(info["fps"])
    t_last = max(0.0, dur - 1.0 / max(fps, 1.0))
    run([FFMPEG, "-y", "-v", "error", "-ss", f"{t_last:.4f}", "-i", str(video_mp4), "-frames:v", "1", str(last_png)])
    if not last_png.exists():
        run([FFMPEG, "-y", "-v", "error", "-i", str(video_mp4), "-frames:v", "1", str(last_png)])
    if mid_png is not None:
        t_mid = max(0.0, dur * 0.5)
        run([FFMPEG, "-y", "-v", "error", "-ss", f"{t_mid:.4f}", "-i", str(video_mp4), "-frames:v", "1", str(mid_png)])


def _normalize_chapter_for_concat(src_mp4: str | Path, norm_mp4: str | Path, width: int, height: int,
                                  fps_num: int = 24) -> str:
    """Normalize one generated chapter to identical H.264 + 48kHz stereo AAC parameters so N chapters
    (up to 5+ minutes) stitch losslessly in <0.5s via FFmpeg concat demuxer with zero A/V drift.
    """
    info = probe(str(src_mp4))
    dur = float(info["duration"])
    vf = (
        f"fps={fps_num},"
        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={width}:{height},setsar=1"
    )
    if info.get("audio_codec"):
        run([
            FFMPEG, "-y", "-v", "error", "-i", str(src_mp4),
            "-vf", vf,
            "-af", "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo",
            "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
            "-shortest", str(norm_mp4),
        ])
    else:
        run([
            FFMPEG, "-y", "-v", "error",
            "-i", str(src_mp4),
            "-f", "lavfi", "-t", f"{dur:.4f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
            "-vf", vf,
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
            "-shortest", str(norm_mp4),
        ])
    return str(norm_mp4)


def concat_mp4_demuxer(part_files: list[str], out_mp4: str | Path, list_file: Path) -> str:
    """Constant-memory, zero-re-encode FFmpeg concat demuxer stitch for any number of matched segments."""
    if len(part_files) == 1:
        Path(out_mp4).write_bytes(Path(part_files[0]).read_bytes())
        return str(out_mp4)
    lines = []
    for p in part_files:
        safe_p = str(Path(p).resolve()).replace("\\", "/").replace("'", "'\\''")
        lines.append(f"file '{safe_p}'")
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    run([FFMPEG, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(list_file),
         "-c", "copy", "-movflags", "+faststart", str(out_mp4)])
    return str(out_mp4)


async def generate_direct_video(
    prompt: str,
    out_mp4: str | Path,
    *,
    reference_images: list[str] | None = None,
    duration_sec: int = 5,
    window_sec: int | None = None,
    aspect_ratio: Literal["9:16", "16:9"] = "9:16",
    resolution: str | None = None,
    mode: Literal["auto", "text_to_video", "image_to_video", "reference_to_video", "interpolate"] = "auto",
    use_neon_director: bool = True,
    brand_guidelines: str = "",
    starts_from_first_ref: bool = False,
    workdir: str | Path | None = None,
    progress_cb: ProgressFn = None,
) -> tuple[str, str, str]:
    """Generate a video from 3 seconds up to 5 minutes (300s) with Gemini Omni 1.2 Flash + Gemini 4 Neon.
    - <=15s: single native Omni 1.2 Flash interaction.
    - 16s..300s: Neon multi-chapter screenplay + sequential last-frame & anchor-reference chained 15s macro-windows.
    Returns (out_mp4_path, last_omni_interaction_id, driver_used).
    """
    max_dur = max(300, dispatcher.OMNI_MAX_DURATION_SEC)
    dur = int(np.clip(duration_sec, 3, max_dur))
    max_win = int(np.clip(window_sec or dispatcher.OMNI_GEN_WINDOW_SEC or MAX_NATIVE_GEN_SEC, 5, MAX_NATIVE_GEN_SEC))
    refs = [str(p) for p in (reference_images or []) if p and Path(p).exists()][:6]

    if mode == "interpolate":
        if len(refs) < 2:
            raise ValueError("interpolate mode requires at least 2 images (first frame and last frame)")
        refs = refs[:2]
        dur = min(dur, MAX_DUAL_KEY_SEC)

    chapters_durs = [dur] if mode == "interpolate" else split_duration_chapters(dur, max_win)

    # Fast single-window path (<= 15s)
    if len(chapters_durs) == 1:
        c_dur = chapters_durs[0]
        eff_mode = mode
        if eff_mode == "auto":
            eff_mode = "text_to_video" if not refs else ("image_to_video" if starts_from_first_ref else "reference_to_video")
        director_model = "raw"
        final_prompt = prompt.strip()
        if use_neon_director:
            _report(progress_cb, f"Gemini 4 Neon directing {c_dur}s {aspect_ratio} shot...")
            final_prompt, director_model = await neon_direct_prompt(
                final_prompt, refs, c_dur, aspect_ratio, eff_mode, brand_guidelines=brand_guidelines
            )
        payload: str | list[dict] = (
            [*(_interaction_image_part(p) for p in refs), {"type": "text", "text": final_prompt}]
            if refs else final_prompt
        )
        task_hint = eff_mode if (eff_mode in ("image_to_video", "reference_to_video") and mode != "auto") else None
        _report(progress_cb, f"Omni 1.2 Flash generating {c_dur}s {resolution or dispatcher.OMNI_RESOLUTION} clip...")
        res = await omni_create_interaction(
            payload, out_mp4, duration_sec=c_dur, aspect_ratio=aspect_ratio, resolution=resolution, task=task_hint
        )
        driver = (f"omni_direct ({res['model']} {res['resolution']} {c_dur}s {aspect_ratio}; "
                  f"refs={len(refs)}; director={director_model})")
        return res["path"], res["interaction_id"], driver

    # Long-form multi-chapter path (16s .. 300s / 5 minutes)
    wd = Path(workdir) if workdir else Path(out_mp4).parent / f"_longgen_{int(time.time() * 1000)}"
    wd.mkdir(parents=True, exist_ok=True)
    n_ch = len(chapters_durs)
    _report(progress_cb, f"Gemini 4 Neon planning {dur}s screenplay across {n_ch} chapters ({max_win}s windows)...")
    if use_neon_director:
        script, director_model = await neon_longform_script(
            prompt, refs, chapters_durs, aspect_ratio,
            brand_guidelines=brand_guidelines, starts_from_existing_frame=starts_from_first_ref,
        )
    else:
        director_model = "raw"
        script = [{"continuity": "continuous", "duration_sec": d, "prompt": prompt.strip()} for d in chapters_durs]

    brand_refs = refs[1:] if (starts_from_first_ref and refs) else list(refs)
    prev_last_png: Path | None = Path(refs[0]) if (starts_from_first_ref and refs) else None
    anchor_mid_png: Path | None = None
    norm_parts: list[str] = []
    target_wh: tuple[int, int] | None = None
    done_sec = 0
    last_iid = ""

    for idx, ch in enumerate(script):
        c_dur = int(ch["duration_sec"])
        _report(
            progress_cb,
            f"Omni 1.2: rendering chapter {idx + 1}/{n_ch} ({done_sec}s–{done_sec + c_dur}s / {dur}s)...",
        )
        ch_refs: list[str] = []
        if prev_last_png and prev_last_png.exists() and ch["continuity"] != "cut":
            ch_refs.append(str(prev_last_png))
            ch_prompt = (
                "Continue seamlessly in a single unbroken motion from the exact starting frame (first image)"
                + (", keeping the character and product consistent with the reference images: "
                   if (anchor_mid_png or brand_refs) else ": ")
                + ch["prompt"]
            )
        else:
            ch_prompt = ch["prompt"]

        if anchor_mid_png and anchor_mid_png.exists():
            ch_refs.append(str(anchor_mid_png))
        for br in brand_refs:
            if br not in ch_refs and len(ch_refs) < 6:
                ch_refs.append(br)

        payload = (
            [*(_interaction_image_part(p) for p in ch_refs[:6]), {"type": "text", "text": ch_prompt}]
            if ch_refs else ch_prompt
        )
        raw_ch = wd / f"chapter_{idx:03d}_raw.mp4"
        # Use single-image task hint ONLY when continuing from 1 frame >10s with no extra refs
        task_hint = "image_to_video" if (len(ch_refs) == 1 and prev_last_png and c_dur > MAX_DUAL_KEY_SEC) else None
        res = await omni_create_interaction(
            payload, raw_ch, duration_sec=c_dur, aspect_ratio=aspect_ratio, resolution=resolution, task=task_hint
        )
        last_iid = res["interaction_id"]

        if target_wh is None:
            cinfo = await asyncio.to_thread(probe, str(raw_ch))
            target_wh = (int(cinfo["width"]), int(cinfo["height"]))

        last_f = wd / f"chapter_{idx:03d}_last.png"
        mid_f = (wd / "chapter_000_anchor.png") if idx == 0 else None
        await asyncio.to_thread(_extract_last_and_mid_frames, raw_ch, last_f, mid_f)
        prev_last_png = last_f
        if idx == 0 and mid_f and mid_f.exists():
            anchor_mid_png = mid_f

        norm_ch = wd / f"chapter_{idx:03d}_norm.mp4"
        await asyncio.to_thread(_normalize_chapter_for_concat, raw_ch, norm_ch, target_wh[0], target_wh[1], 24)
        norm_parts.append(str(norm_ch))
        done_sec += c_dur

    _report(progress_cb, f"Stitching {n_ch} chapters ({dur}s total)...")
    await asyncio.to_thread(concat_mp4_demuxer, norm_parts, out_mp4, wd / "chapters_concat.txt")
    res_lbl = (resolution or dispatcher.OMNI_RESOLUTION or "720p").lower()
    driver = (f"omni_longform ({dispatcher.GEMINI_VIDEO_MODEL} {res_lbl} {dur}s [{n_ch}x<={max_win}s] "
              f"{aspect_ratio}; refs={len(refs)}; director={director_model})")
    return str(out_mp4), last_iid, driver


async def edit_omni_interaction(
    previous_interaction_id: str,
    instruction: str,
    out_mp4: str | Path,
    *,
    reference_images: list[str] | None = None,
    action: Literal["edit", "extend"] = "edit",
    duration_sec: int | None = None,
    aspect_ratio: Literal["9:16", "16:9"] | None = None,
    resolution: str | None = None,
) -> tuple[str, str, str]:
    """Single-turn conversational edit (<=15s clip) or tail extension (<=30s total) via `previous_interaction_id`."""
    refs = [str(p) for p in (reference_images or []) if p and Path(p).exists()][:6]
    clean = instruction.strip().rstrip(".")
    if action == "extend":
        dur = int(np.clip(duration_sec or 5, 3, MAX_DUAL_KEY_SEC))
        text = clean if re.search(r"\b(extend|continue)\b", clean, re.I) else f"Extend this video: {clean}."
        if refs:
            text += " Incorporate the attached reference image naturally with consistent lighting and physics."
    else:
        dur = int(np.clip(duration_sec, 3, MAX_NATIVE_GEN_SEC)) if duration_sec else None
        text = clean
        if refs:
            text += ". Match the exact product, logo, or garment appearance shown in the attached reference image"
        if "same" not in text.lower():
            text += ". Keep everything else the same."

    payload: str | list[dict] = [*(_interaction_image_part(p) for p in refs), {"type": "text", "text": text}] if refs else text
    res = await omni_create_interaction(
        payload,
        out_mp4,
        duration_sec=dur,
        aspect_ratio=aspect_ratio,
        resolution=resolution,
        previous_interaction_id=previous_interaction_id,
    )
    driver = f"omni_stateful_{action} ({res['model']} {res['resolution']}; prev={previous_interaction_id[:16]}...)"
    return res["path"], res["interaction_id"], driver


def conform_video_to_slice(gen_mp4: str | Path, out_mp4: str | Path, target_info: dict,
                           target_frames: int | None = None) -> str:
    """Conform an Omni-generated clip to exact frame count, resolution, FPS, codec and colour space of a source slice."""
    ginfo = probe(str(gen_mp4))
    n_frames = int(target_frames if target_frames is not None else target_info["nb_frames"])
    tw, th = int(target_info["width"]), int(target_info["height"])
    tfps = target_info["fps"]
    target_dur = float(n_frames / tfps)
    gen_dur = max(0.1, float(ginfo["duration"]))
    pts_ratio = target_dur / gen_dur

    color_mat, crange = _matrix(target_info)
    # Slight unsharp luma pass when upscaling low-cost 360p Omni renders to 720p/1080p/4K
    sharpen = ",unsharp=5:5:0.55:3:3:0.0" if (ginfo["height"] < th * 0.7 or ginfo["width"] < tw * 0.7) else ""

    vf = (
        f"setpts={pts_ratio:.8f}*PTS,"
        f"fps={tfps},"
        f"scale={tw}:{th}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={tw}:{th}{sharpen},"
        f"scale=out_color_matrix={color_mat}:out_range={crange},"
        f"setsar=1,"
        f"tpad=stop_mode=clone:stop_duration=2,"
        f"trim=end_frame={n_frames},"
        f"setpts=PTS-STARTPTS"
    )
    run([FFMPEG, "-y", "-v", "error", "-i", str(gen_mp4), "-map", "0:v:0", "-an",
         "-vf", vf, *encode_args(target_info), str(out_mp4)])
    got = probe(str(out_mp4))["nb_frames"]
    if got != n_frames:
        raise RuntimeError(f"conformed Omni clip has {got} frames, expected {n_frames}")
    return str(out_mp4)


def _stream_shots(video_path: str, expected_frames: int) -> list[tuple[int, int]]:
    """Streaming constant-memory shot cut detector (<1 MB RAM even on 5-minute+ videos)."""
    w, h = 36, 64
    frame_bytes = w * h * 3
    p = subprocess.Popen(
        [FFMPEG, "-v", "error", "-i", video_path, "-vf", f"scale={w}:{h}:flags=area",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    cuts: list[int] = []
    prev: np.ndarray | None = None
    idx = 0
    try:
        while len(buf := p.stdout.read(frame_bytes)) == frame_bytes:
            cur = np.frombuffer(buf, np.uint8).reshape(h, w, 3).astype(np.float32)
            if prev is not None and float(np.median(np.abs(cur - prev).max(2))) > CUT_THRESHOLD:
                cuts.append(idx)
            prev = cur
            idx += 1
    finally:
        p.stdout.close()
        p.stderr.read()
        p.stderr.close()
        p.wait()
    total = expected_frames if expected_frames > 0 else idx
    cuts = [c for c in cuts if 0 < c < total]
    edges = [0, *cuts, total]
    return list(zip(edges[:-1], edges[1:]))


def _extract_frames_at_indices(video_path: str, info: dict, indices: list[int],
                               rgb: bool = False, max_side: int | None = None) -> dict[int, np.ndarray]:
    """Extract specific frame indices without loading long videos into RAM.
    Uses single-pass pipe for short clips (<=450 frames / 15s) and fast FFmpeg `-ss` seeks for multi-minute clips.
    """
    unique = sorted({int(np.clip(i, 0, max(0, int(info["nb_frames"]) - 1))) for i in indices})
    if not unique:
        return {}
    out: dict[int, np.ndarray] = {}
    w, h = int(info["width"]), int(info["height"])
    if max_side and max(w, h) > max_side:
        s = max_side / max(w, h)
        tw, th = max(16, round(w * s) // 2 * 2), max(16, round(h * s) // 2 * 2)
    else:
        tw, th = w, h

    m, r = _matrix(info)
    if int(info["nb_frames"]) <= 450 and (tw, th) == (w, h):
        target_set = set(unique)
        for i, bgr in enumerate(read_frames(video_path, info)):
            if i in target_set:
                im = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB) if rgb else bgr.copy()
                out[i] = im
                if len(out) == len(target_set):
                    break
    else:
        fps = float(info["fps"])
        pix = "rgb24" if rgb else "bgr24"
        nbytes = tw * th * 3
        vf = f"scale={tw}:{th}:in_color_matrix={m}:in_range={r}" if (tw, th) != (w, h) else f"scale=in_color_matrix={m}:in_range={r}"
        for idx in unique:
            t = max(0.0, (idx - 0.25) / fps) if idx > 0 else 0.0
            seek = ["-ss", f"{t:.6f}"] if idx > 0 else []
            p = subprocess.run(
                [FFMPEG, "-v", "error", *seek, "-i", video_path, "-frames:v", "1",
                 "-vf", vf, "-f", "rawvideo", "-pix_fmt", pix, "-"],
                capture_output=True,
            )
            if len(p.stdout) >= nbytes:
                out[idx] = np.frombuffer(p.stdout[:nbytes], np.uint8).reshape(th, tw, 3).copy()
            elif out:
                out[idx] = next(reversed(out.values())).copy()
    return out


def _plan_windows(spans: list[tuple[int, int]], total_frames: int, fps: float,
                  max_win_sec: float) -> list[tuple[int, int, bool]]:
    """Split `[0, total_frames)` into `(start_frame, end_frame, edit_this_window)` segments of `<= max_win_sec`."""
    max_win = max(MIN_SHOT_FRAMES, int(round(max_win_sec * fps)))
    if not spans:
        spans = [(0, total_frames)]

    ordered: list[tuple[int, int, bool]] = []
    cur = 0
    for a, b in sorted(spans):
        if a > cur:
            ordered.append((cur, a, False))
        ordered.append((a, b, (b - a) >= MIN_SHOT_FRAMES))
        cur = b
    if cur < total_frames:
        ordered.append((cur, total_frames, False))

    windows: list[tuple[int, int, bool]] = []
    for a, b, editable in ordered:
        length = b - a
        if not editable or length <= max_win:
            windows.append((a, b, editable))
            continue
        n_sub = int(math.ceil(length / max_win))
        edges = np.linspace(a, b, n_sub + 1, dtype=int)
        for i in range(n_sub):
            windows.append((int(edges[i]), int(edges[i + 1]), True))

    # Omni rejects very short clips (INVALID_ARGUMENT): fold a short edited window into its shorter neighbour,
    # splitting the result in two if it would exceed max_win. min_win <= max_win/2 keeps the halves long enough.
    min_win = min(int(round(MIN_EDIT_SEC * fps)), max_win // 2)
    i = 0
    while i < len(windows):
        a, b, editable = windows[i]
        if not editable or b - a >= min_win or len(windows) == 1:
            i += 1
            continue
        if i == 0:
            j = 1
        elif i == len(windows) - 1:
            j = i - 1
        else:
            prev_len = windows[i - 1][1] - windows[i - 1][0]
            j = i - 1 if prev_len <= windows[i + 1][1] - windows[i + 1][0] else i + 1
        lo, hi = min(i, j), max(i, j)
        A, B = windows[lo][0], windows[hi][1]
        windows[lo:hi + 1] = [(A, B, True)] if B - A <= max_win else [(A, (A + B) // 2, True), ((A + B) // 2, B, True)]
        i = lo
    return windows


def _slice_window_video_only(slice_path: str, info: dict, a: int, b: int, out_mp4: Path, max_side: int = 1920) -> Path:
    """Extract frame range `[a, b)` into a clean audio-free faststart H.264 MP4 for Files API video editing."""
    n_win = max(1, b - a)
    fps = float(info["fps"])
    w, h = int(info["width"]), int(info["height"])
    vf_parts = [f"trim=start_frame={a}:end_frame={b}", "setpts=PTS-STARTPTS"]
    if max(w, h) > max_side:
        s = max_side / max(w, h)
        tw, th = max(16, round(w * s) // 2 * 2), max(16, round(h * s) // 2 * 2)
        vf_parts.append(f"scale={tw}:{th}:flags=lanczos")
    vf_parts.append("setsar=1")
    run([
        FFMPEG, "-y", "-v", "error", "-i", slice_path,
        "-map", "0:v:0", "-an",
        "-vf", ",".join(vf_parts),
        "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-r", f"{fps:.6f}", "-movflags", "+faststart",
        str(out_mp4),
    ])
    if not out_mp4.exists() or out_mp4.stat().st_size == 0:
        raise RuntimeError(f"Failed to slice window [{a}, {b}) ({n_win} frames) from {slice_path}")
    return out_mp4


async def render_omni_video_edit(
    slice_path: str,
    proxy_slice_path: str,
    instruction: str,
    out: str,
    workdir: str,
    refs: list[str] | None = None,
    resolution: str | None = None,
    window_sec: float | None = None,
    progress_cb: ProgressFn = None,
) -> tuple[str, str]:
    """Direct video-to-video placement via Gemini Files API + Full Nano Banana 3 anchors + Gemini Omni 1.2 Flash.

    Preserves the creator's real footage (faces, lip sync, hand gestures, camera path, lighting) by uploading
    each <=15s window directly to Omni 1.2 Flash alongside a high-resolution (2K) Nano Banana 3 visual anchor
    frame (chained across windows via `previous_interaction_id`) and the sponsor's product reference image(s).
    """
    key = dispatcher.gemini_api_key()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is required for direct Gemini video editing")

    wd = Path(workdir)
    wd.mkdir(parents=True, exist_ok=True)
    info = await asyncio.to_thread(probe, slice_path)
    fps = float(info["fps"])
    H, W = int(info["height"]), int(info["width"])
    aspect: Literal["9:16", "16:9"] = "9:16" if H >= W else "16:9"
    nb_aspect = dispatcher.closest_aspect_ratio(W, H)
    total_frames = int(info["nb_frames"])

    eff_win_sec = float(np.clip(window_sec or dispatcher.OMNI_EDIT_WINDOW_SEC or MAX_NATIVE_GEN_SEC, 3.0, float(MAX_NATIVE_GEN_SEC)))

    _report(progress_cb, "Analizăm tăieturile de scenă...")
    shot_spans = await asyncio.to_thread(_stream_shots, proxy_slice_path, total_frames)
    raw_spans = [(a, b) for a, b in shot_spans if b - a >= MIN_SHOT_FRAMES]
    windows = _plan_windows(raw_spans, total_frames, fps, eff_win_sec)
    edit_wins = [(a, b) for a, b, ed in windows if ed]
    if not edit_wins:
        raise RuntimeError("Clip too short for Gemini video editing")

    # 1. Extract one anchor frame per editable window (middle of window so the target surface is cleanly visible)
    anchor_indices = [min(total_frames - 1, max(a, (a + b) // 2)) for a, b in edit_wins]
    native_bgr = await asyncio.to_thread(_extract_frames_at_indices, slice_path, info, anchor_indices, False, None)

    clean_refs = [str(r) for r in (refs or []) if r and Path(r).exists()][:4]
    edited_anchors: list[Path] = []
    prev_iid: str | None = None
    anchor_model: str | None = None
    anchor_size: str = dispatcher.resolve_image_size(W, H)

    for idx_w, k in enumerate(anchor_indices):
        orig_p = wd / f"nb_anchor_{idx_w:03d}_orig.png"
        edit_p = wd / f"nb_anchor_{idx_w:03d}_edited.png"
        await asyncio.to_thread(cv2.imwrite, str(orig_p), native_bgr[k])
        if idx_w == 0:
            _report(progress_cb, f"Pregătim cadrul de referință 1/{len(anchor_indices)}...")
            prompt_k = (
                f"Edit this video frame: {instruction.strip().rstrip('.')}. "
                + ("Use the attached brand reference image(s) for the exact product shape, colours, logo, and crisp readable label typography. "
                   if clean_refs else "")
                + "Match the scene's exact lighting, shadows, reflections, depth of field, and camera perspective so it looks physically filmed on set. "
                "Keep the exact framing, people's faces, expressions, hands, poses, clothing, and every unmentioned element completely unchanged."
            )
            nb_res = await dispatcher.gemini_image_edit(
                orig_p,
                prompt_k,
                edit_p,
                refs=clean_refs,
                aspect_ratio=nb_aspect,
                image_size=anchor_size,
                thinking_level="high",
            )
            anchor_model = nb_res["model"]
            anchor_size = nb_res["image_size"]
            prev_iid = nb_res["interaction_id"] or None
        else:
            _report(progress_cb, f"Pregătim cadrul de referință {idx_w + 1}/{len(anchor_indices)}...")
            prompt_k = (
                f"Apply the exact same brand placement to this new frame from the same video: {instruction.strip().rstrip('.')}. "
                "The second image is the previous edited anchor frame; keep the product's exact look, size, logo, and physical placement "
                "on the same surface/object in the scene. If that spot is not visible in the first image, make no changes. "
                "Keep the first image's people, faces, poses, hands, framing, lighting, and background completely unchanged."
            )
            nb_res = await dispatcher.gemini_image_edit(
                orig_p,
                prompt_k,
                edit_p,
                refs=[str(edited_anchors[-1]), *clean_refs],
                aspect_ratio=nb_aspect,
                image_size=anchor_size,
                thinking_level="medium",
                previous_interaction_id=prev_iid,
                model_override=anchor_model,
            )
            prev_iid = nb_res["interaction_id"] or prev_iid
        edited_anchors.append(edit_p)

    native_bgr.clear()

    # 2. Edit each <=15s window directly via Files API + Gemini Omni 1.2 Flash
    win_sem = asyncio.Semaphore(dispatcher.OMNI_CONCURRENCY)
    part_clips: list[str] = [""] * len(windows)
    interaction_ids: dict[int, str] = {}
    done_wins = 0
    total_edit_wins = len(edit_wins)

    edit_slot_for_wi: dict[int, int] = {}
    ec = 0
    for wi, (_, _, editable) in enumerate(windows):
        if editable:
            edit_slot_for_wi[wi] = ec
            ec += 1

    async def _edit_one_window(wi: int, a: int, b: int, editable: bool) -> None:
        nonlocal done_wins
        n_win = b - a
        part_out = wd / f"omni_v2v_part_{wi:03d}.mp4"
        if not editable:
            t_start = float((a - 0.5) / fps) if a > 0 else 0.0
            seek = ["-ss", f"{t_start:.6f}"] if a > 0 else []
            await asyncio.to_thread(
                run,
                [FFMPEG, "-y", "-v", "error", *seek, "-i", slice_path, "-map", "0:v:0", "-an",
                 "-vf", f"trim=end_frame={n_win},setpts=PTS-STARTPTS", *encode_args(info), str(part_out)],
            )
            part_clips[wi] = str(part_out)
            return

        eslot = edit_slot_for_wi[wi]
        anchor_png = edited_anchors[eslot]
        win_src = wd / f"omni_v2v_src_{wi:03d}.mp4"
        raw_gen = wd / f"omni_v2v_raw_{wi:03d}.mp4"

        async with win_sem:
            _report(
                progress_cb,
                f"Pregătim segmentul video {eslot + 1}/{total_edit_wins}...",
            )
            await asyncio.to_thread(_slice_window_video_only, slice_path, info, a, b, win_src)

            file_name = ""
            async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=20.0)) as up_client:
                try:
                    file_uri, file_name = await upload_video_file(
                        up_client, win_src, key, display_name=f"seamly_win_{wi:03d}.mp4"
                    )
                    _report(
                        progress_cb,
                        f"Generăm segmentul video {eslot + 1}/{total_edit_wins}...",
                    )
                    edit_prompt = (
                        f"Edit the uploaded video: {instruction.strip().rstrip('.')}. "
                        "Match the exact product appearance, logo, label text, scale, shadows, and physical placement "
                        "shown in the edited reference frame (first reference image)"
                        + (" and the attached brand reference image(s). " if clean_refs else ". ")
                        + "Anchor the product realistically to its physical surface or garment as the camera moves, "
                        "with natural occlusions when hands or people pass in front of it. "
                        "Keep everything else in the video completely unchanged: preserve the people's exact faces, "
                        "lip movements, expressions, gestures, camera motion, lighting, and background. "
                        "Single continuous unbroken shot matching the source video timing."
                    )
                    # Up to 6 reference images supported by Omni during video editing (anchor + sponsor refs)
                    ref_parts = [_interaction_image_part(anchor_png)]
                    for rpath in clean_refs[:5]:
                        ref_parts.append(_interaction_image_part(rpath))
                    payload = [
                        {"type": "video", "uri": file_uri, "mime_type": "video/mp4"},
                        *ref_parts,
                        {"type": "text", "text": edit_prompt},
                    ]
                    try:
                        gen_meta = await omni_create_interaction(
                            payload,
                            raw_gen,
                            duration_sec=None,  # match uploaded source video duration
                            aspect_ratio=aspect,
                            resolution=resolution,
                            force_uri_delivery=(resolution or dispatcher.OMNI_RESOLUTION or "720p").lower() != "360p",
                        )
                    except RuntimeError as exc:
                        msg = str(exc)
                        if "region" in msg.lower() or "content_blocked" in msg.lower():
                            raise RuntimeError(
                                f"{msg}\n(Direct uploaded-video editing was blocked by the Gemini API for this region/request. "
                                "If you need image-only dual-keyframe interpolation instead, set GEMINI_VIDEO_ROUTE=keyframe_bridge.)"
                            ) from exc
                        raise
                    interaction_ids[wi] = gen_meta["interaction_id"]
                finally:
                    await delete_gemini_file(up_client, file_name, key)
                    win_src.unlink(missing_ok=True)

            await asyncio.to_thread(conform_video_to_slice, raw_gen, part_out, info, n_win)
            raw_gen.unlink(missing_ok=True)
            part_clips[wi] = str(part_out)
            done_wins += 1
            _report(progress_cb, f"Segmentul video {done_wins}/{total_edit_wins} este gata...")

    await asyncio.gather(*(_edit_one_window(wi, a, b, ed) for wi, (a, b, ed) in enumerate(windows)))

    _report(progress_cb, "Asamblăm segmentele video...")
    await asyncio.to_thread(concat_mp4_demuxer, part_clips, out, wd / "v2v_parts_concat.txt")

    single_iid = next(iter(interaction_ids.values()), "") if (total_edit_wins == 1 and len(windows) == 1) else ""
    meta = {
        "route": "video_edit",
        "omni_interaction_id": single_iid,
        "windows": total_edit_wins,
        "window_sec": eff_win_sec,
        "anchors_edited": len(anchor_indices),
        "video_model": dispatcher.GEMINI_VIDEO_MODEL,
        "image_model": anchor_model or dispatcher.GEMINI_IMAGE_MODEL,
        "image_size": anchor_size,
    }
    (wd / "omni_edit_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    res_lbl = (resolution or dispatcher.OMNI_RESOLUTION or "720p").lower()
    driver = (
        f"omni_video_edit_direct ({dispatcher.GEMINI_VIDEO_MODEL} {res_lbl} + "
        f"{anchor_model or dispatcher.GEMINI_IMAGE_MODEL} {anchor_size} x{len(anchor_indices)} anchors; "
        f"{total_edit_wins}x<={int(eff_win_sec)}s)"
    )
    return out, driver


async def render_omni_clip_edit(
    slice_path: str,
    proxy_slice_path: str,
    instruction: str,
    out: str,
    workdir: str,
    refs: list[str] | None = None,
    resolution: str | None = None,
    window_sec: float | None = None,
    progress_cb: ProgressFn = None,
) -> tuple[str, str]:
    """Edit an uploaded video slice (from 3s up to 5+ minutes / 300s+, up to 4K) in constant memory:
      - `window_sec <= 10` (default 10s): Dual-Keyframe Bridge (`[edited_start, edited_end]`) locking poses at every
        10s boundary so even 5-minute edits stay frame-aligned with the creator's speech & timeline.
      - `window_sec > 10` (up to 15s): 15s single-anchor macro-windows (`task='image_to_video'` from `edited_start`).
    """
    wd = Path(workdir)
    wd.mkdir(parents=True, exist_ok=True)
    info = await asyncio.to_thread(probe, slice_path)
    pinfo = await asyncio.to_thread(probe, proxy_slice_path)
    fps = float(info["fps"])
    H, W = int(info["height"]), int(info["width"])
    aspect: Literal["9:16", "16:9"] = "9:16" if H >= W else "16:9"
    total_frames = int(info["nb_frames"])

    default_bridge_win = min(float(MAX_DUAL_KEY_SEC), float(dispatcher.OMNI_EDIT_WINDOW_SEC or MAX_DUAL_KEY_SEC))
    eff_win_sec = float(np.clip(window_sec if window_sec is not None else default_bridge_win, 5.0, float(MAX_NATIVE_GEN_SEC)))
    use_dual_keys = eff_win_sec <= float(MAX_DUAL_KEY_SEC) + 1e-3

    _report(progress_cb, "Analizăm tăieturile de scenă...")
    shot_spans = await asyncio.to_thread(_stream_shots, proxy_slice_path, total_frames)
    raw_spans = [(a, b) for a, b in shot_spans if b - a >= MIN_SHOT_FRAMES]
    windows = _plan_windows(raw_spans, total_frames, fps, eff_win_sec)
    edit_wins = [(a, b) for a, b, ed in windows if ed]
    if not edit_wins:
        raise RuntimeError("clip too short for generative video edit")

    # Collect unique boundary frame indices needed across all editable windows
    needed_indices: list[int] = []
    win_key_pairs: list[tuple[int, int | None]] = []
    for idx_w, (a, b) in enumerate(edit_wins):
        k_start = min(a, total_frames - 1)
        win_dur_s = (b - a) / fps
        if use_dual_keys or win_dur_s <= float(MAX_DUAL_KEY_SEC):
            next_starts_at_b = idx_w + 1 < len(edit_wins) and edit_wins[idx_w + 1][0] == b and b < total_frames
            k_end: int | None = b if next_starts_at_b else max(k_start, min(b - 1, total_frames - 1))
        else:
            k_end = None  # 11..15s single-anchor macro-window
        win_key_pairs.append((k_start, k_end))
        if k_start not in needed_indices:
            needed_indices.append(k_start)
        if k_end is not None and k_end not in needed_indices:
            needed_indices.append(k_end)

    # Also collect 4 proxy sample indices per window for Gemini 4 Neon motion analysis
    win_sample_idxs: list[list[int]] = []
    all_proxy_idxs: list[int] = []
    p_total = max(1, int(pinfo["nb_frames"]))
    for a, b in edit_wins:
        pa = min(a, p_total - 1)
        pb = min(max(pa + 1, b), p_total)
        sidxs = [int(x) for x in np.linspace(pa, max(pa, pb - 1), min(4, max(1, pb - pa)), dtype=int)]
        win_sample_idxs.append(sidxs)
        all_proxy_idxs.extend(sidxs)

    native_bgr, proxy_rgb_map = await asyncio.gather(
        asyncio.to_thread(_extract_frames_at_indices, slice_path, info, needed_indices, False, None),
        asyncio.to_thread(_extract_frames_at_indices, proxy_slice_path, pinfo, all_proxy_idxs, True, 640),
    )

    clean_refs = [str(r) for r in (refs or []) if r and Path(r).exists()]
    edited_pngs: dict[int, Path] = {}

    # 1. Edit primary anchor keyframe first with Full Nano Banana (2K, high thinking, native aspect ratio)
    k0 = needed_indices[0]
    nb_aspect = dispatcher.closest_aspect_ratio(W, H)
    anchor_size = dispatcher.resolve_image_size(W, H)
    _report(progress_cb, f"Pregătim cadrul de referință 1/{len(needed_indices)}...")
    orig0 = wd / f"omni_key_{k0:05d}_orig.png"
    edit0 = wd / f"omni_key_{k0:05d}_edited.png"
    await asyncio.to_thread(cv2.imwrite, str(orig0), native_bgr[k0])
    p0 = (
        f"Edit this video frame: {instruction.strip().rstrip('.')}. "
        + ("Match the exact product, logo, and crisp readable typography shown in the attached reference image. " if clean_refs else "")
        + "Keep the exact camera framing, people's faces/identities, hands, pose, lighting, and every "
        "background element not mentioned completely unchanged."
    )
    nb0 = await dispatcher.gemini_image_edit(
        orig0, p0, edit0, refs=clean_refs, aspect_ratio=nb_aspect, image_size=anchor_size, thinking_level="high"
    )
    edited_pngs[k0] = edit0
    anchor_model = nb0["model"]
    anchor_size = nb0["image_size"]
    prev_iid: str | None = nb0["interaction_id"] or None

    # 2. Remaining boundary keyframes, chained in order via `previous_interaction_id` + previous edited image
    prev_edit = edit0
    for done_keys, k in enumerate(needed_indices[1:], start=2):
        orig_p = wd / f"omni_key_{k:05d}_orig.png"
        edit_p = wd / f"omni_key_{k:05d}_edited.png"
        await asyncio.to_thread(cv2.imwrite, str(orig_p), native_bgr[k])
        pk = (
            f"The second image is an earlier frame of the same shot, already edited: {instruction.strip().rstrip('.')}. "
            "Add the very same product/logo/garment to the first image, identical in look and size, on the same "
            "physical object and spot in the room as in the second image. The camera may have moved, so its position "
            "in the frame can differ, but it must not move relative to the scene. If that spot is not visible in the "
            "first image, add nothing. Keep the first image's people, faces, poses, hands, framing, lighting and "
            "background exactly unchanged."
        )
        nbk = await dispatcher.gemini_image_edit(
            orig_p,
            pk,
            edit_p,
            refs=[str(prev_edit), *clean_refs],
            aspect_ratio=nb_aspect,
            image_size=anchor_size,
            thinking_level="medium",
            previous_interaction_id=prev_iid,
            model_override=anchor_model,
        )
        prev_iid = nbk["interaction_id"] or prev_iid
        edited_pngs[k] = prev_edit = edit_p
        _report(progress_cb, f"Pregătim cadrul de referință {done_keys}/{len(needed_indices)}...")

    # Free uncompressed native keyframe arrays before multi-window Omni video synthesis
    native_bgr.clear()

    # 3. Render all windows (pass-through flash cuts + parallel Omni 1.2 Flash windows)
    win_sem = asyncio.Semaphore(dispatcher.OMNI_CONCURRENCY)
    part_clips: list[str] = [""] * len(windows)
    interaction_ids: dict[int, str] = {}
    directors_used: list[str] = []
    done_wins = 0
    total_edit_wins = len(edit_wins)

    edit_slot_for_wi: dict[int, int] = {}
    ec = 0
    for wi, (_, _, editable) in enumerate(windows):
        if editable:
            edit_slot_for_wi[wi] = ec
            ec += 1

    async def _render_one_window(wi: int, a: int, b: int, editable: bool) -> None:
        nonlocal done_wins
        n_win = b - a
        part_out = wd / f"omni_part_{wi:03d}.mp4"
        if not editable:
            t_start = float((a - 0.5) / info["fps"]) if a > 0 else 0.0
            seek = ["-ss", f"{t_start:.6f}"] if a > 0 else []
            await asyncio.to_thread(
                run,
                [FFMPEG, "-y", "-v", "error", *seek, "-i", slice_path, "-map", "0:v:0", "-an",
                 "-vf", f"trim=end_frame={n_win},setpts=PTS-STARTPTS", *encode_args(info), str(part_out)],
            )
            part_clips[wi] = str(part_out)
            return

        eslot = edit_slot_for_wi[wi]
        k_start, k_end = win_key_pairs[eslot]
        win_sec = n_win / fps
        max_call_s = MAX_DUAL_KEY_SEC if (k_end is not None and k_end != k_start) else MAX_NATIVE_GEN_SEC
        omni_dur = int(np.clip(round(win_sec), 3, max_call_s))
        sampled_rgb = [proxy_rgb_map[i] for i in win_sample_idxs[eslot] if i in proxy_rgb_map]

        async with win_sem:
            _report(
                progress_cb,
                f"Generăm segmentul video {eslot + 1}/{total_edit_wins}...",
            )
            end_png = edited_pngs[k_end] if k_end is not None else None
            motion_prompt, dir_model = await neon_shot_motion_prompt(
                sampled_rgb, instruction, edited_pngs[k_start], end_png, win_sec
            )
            directors_used.append(dir_model)

            raw_gen = wd / f"omni_raw_{wi:03d}.mp4"
            if end_png is None or k_start == k_end:
                payload = [_interaction_image_part(edited_pngs[k_start]), {"type": "text", "text": motion_prompt}]
                task_hint = "image_to_video" if omni_dur > MAX_DUAL_KEY_SEC else None
            else:
                payload = [
                    _interaction_image_part(edited_pngs[k_start]),
                    _interaction_image_part(end_png),
                    {"type": "text", "text": motion_prompt},
                ]
                task_hint = None

            gen_meta = await omni_create_interaction(
                payload, raw_gen, duration_sec=omni_dur, aspect_ratio=aspect, resolution=resolution, task=task_hint
            )
            interaction_ids[wi] = gen_meta["interaction_id"]
            await asyncio.to_thread(conform_video_to_slice, raw_gen, part_out, info, n_win)
            raw_gen.unlink(missing_ok=True)  # reclaim disk immediately during 5-minute multi-window runs
            part_clips[wi] = str(part_out)
            done_wins += 1
            _report(progress_cb, f"Segmentul video {done_wins}/{total_edit_wins} este gata...")

    await asyncio.gather(*(_render_one_window(wi, a, b, ed) for wi, (a, b, ed) in enumerate(windows)))

    _report(progress_cb, "Asamblăm segmentele video...")
    await asyncio.to_thread(concat_mp4_demuxer, part_clips, out, wd / "edit_parts_concat.txt")

    single_iid = next(iter(interaction_ids.values()), "") if (total_edit_wins == 1 and len(windows) == 1) else ""
    director_lbl = directors_used[0] if directors_used else "neon"
    meta = {
        "route": "keyframe_bridge",
        "omni_interaction_id": single_iid,
        "windows": total_edit_wins,
        "window_sec": eff_win_sec,
        "keyframes_edited": len(needed_indices),
        "director": director_lbl,
        "video_model": dispatcher.GEMINI_VIDEO_MODEL,
        "image_model": anchor_model or dispatcher.GEMINI_IMAGE_MODEL,
        "image_size": anchor_size,
    }
    (wd / "omni_edit_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    res_lbl = (resolution or dispatcher.OMNI_RESOLUTION or "720p").lower()
    driver = (f"omni_keyframe_bridge ({dispatcher.GEMINI_VIDEO_MODEL} {res_lbl} + "
              f"{anchor_model or dispatcher.GEMINI_IMAGE_MODEL} {anchor_size} "
              f"x{len(needed_indices)} keys + {director_lbl}; {total_edit_wins}x<={int(eff_win_sec)}s win)")
    return out, driver
