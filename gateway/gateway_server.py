#!/usr/bin/env python3
"""
Raul's 8 GB Laptop — Main API Gateway for React/Vite UI (`gateway/gateway_server.py`)
==============================================================================================

Architecture (optimized for congested Hackathon Wi-Fi):
  - React / Next.js / Vite Frontend connects ONLY to Raul's Gateway (`http://<raul_ip>:8000`).
  - Full 1080p source videos stay locally on Raul's laptop!
  - Raul's Gateway calls Your 16 GB Heavy Node (`http://<your_16gb_ip>:8001`) ONLY for:
      1. `POST /v1/plan_and_comply` (~200 KB JPEG storyboard + JSON -> returns EditPlanJSON)
      2. `POST /v1/vace/inpaint` (~1.2 MB 832x480@16fps control & mask slice -> returns 480p VACE video)
      3. `POST /v1/final_qa` (~80 KB sample output frame -> returns FinalQAReport)
  - Raul's 8 GB GPU locally executes:
      * FFmpeg + NumPy audio/cut/scene deconstruction
      * Row 2: Grounded-SAM 2 video masking
      * Row 3: CoTracker3 fast 2D surface/logo tracking (skips Wi-Fi roundtrip completely!)
      * Row 5: Real-ESRGAN 2x + Alpha-Masked Differential 1080p Compositing + FFmpeg original audio splice

Endpoints for the Frontend UI Team:
  - GET  /api/health
  - GET  /api/sponsors
  - POST /api/sponsors
  - GET  /api/sponsors/{sponsor_id}/image
  - POST /api/upload                        (Raw binary upload `X-Filename: clip.mp4` or `.png` -> returns file_id/path)
  - POST /api/jobs                          (Start dynamic placement / festival audience-targeted job)
  - GET  /api/jobs
  - GET  /api/jobs/{job_id}
  - GET  /api/jobs/{job_id}/events          (Real-time SSE `EventSource` progress stream!)
  - GET  /api/jobs/{job_id}/preview.jpg
  - GET  /api/jobs/{job_id}/video/original
  - GET  /api/jobs/{job_id}/video/customized
"""

from __future__ import annotations

import argparse
import base64
import dataclasses
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import re
import shutil
import sys
import threading
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse
import uuid

import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.adspot_finder import (
    analyze_audio_timeline,
    build_continuous_scenes,
    choose_sample_interval,
    compute_wan21_resolution,
    detect_scene_cuts,
    ensure_ffmpeg,
    extract_single_frame,
    extract_subtitles,
    extract_video_clip,
    fmt_ts,
    probe_video,
    render_storyboard_sheet,
    render_vace_mask_and_preview,
    sample_visual_timeline,
)
from heavy_node.vlm_director import sample_candidate_frames
from gateway.masking_sam2 import GroundedSAM2Masker
from gateway.tracking_cotracker import CoTracker3PlanarSwapper
from gateway.upscale_compositor import DifferentialUpscaleCompositor
from shared.schemas import AudienceContext, SponsorAsset
from shared.sponsor_catalog import SponsorCatalog
from shared import local_llm
from shared.local_llm import LLM_LABEL
from gateway import gemini_cloud


class GatewayOrchestrator:
    def __init__(
        self,
        heavy_node_url: str = "http://127.0.0.1:8001",
        storage_dir: Optional[Path] = None,
    ):
        self.heavy_node_url = heavy_node_url.rstrip("/")
        self.storage_dir = (storage_dir or (ROOT_DIR / "gateway_storage")).resolve()
        self.uploads_dir = self.storage_dir / "uploads"
        self.jobs_dir = self.storage_dir / "jobs"
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self.jobs_dir.mkdir(parents=True, exist_ok=True)

        self.catalog = SponsorCatalog(self.storage_dir / "sponsor_assets")
        self.sam2 = GroundedSAM2Masker()
        self.cotracker = CoTracker3PlanarSwapper()
        self.compositor = DifferentialUpscaleCompositor()

        self.http = requests.Session()
        host = (urlparse(self.heavy_node_url).hostname or "").lower()
        if host in ("localhost", "127.0.0.1", "::1") or host.startswith(("192.168.", "10.", "172.", "100.")):
            self.http.trust_env = False

        # GEMINI_API_KEY set: planning, rendering and QA run on the Gemini API; the heavy node is not needed
        self.cloud = gemini_cloud.enabled() and os.environ.get("USE_GEMINI_CLOUD", "1") != "0"

        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._sse_subscribers: Dict[str, List[queue.Queue]] = {}
        self._lock = threading.Lock()

    def cluster_health(self) -> Dict[str, Any]:
        if self.cloud:  # the rendering backend is the Gemini API; the Studio page reads this field for "online"
            return {
                "gateway_status": "ok",
                "role": "gateway",
                "engines": {"backend": "gemini_api", **gemini_cloud.describe()},
                "heavy_16gb_node_url": "gemini_api",
                "heavy_16gb_node": {"status": "ok", "backend": "gemini_api", **gemini_cloud.describe()},
                "active_jobs_count": len(self._jobs),
            }
        try:
            r = self.http.get(f"{self.heavy_node_url}/health", timeout=4)
            heavy_status = r.json() if r.status_code == 200 else {"status": "error", "code": r.status_code}
        except Exception as exc:
            heavy_status = {"status": "offline", "error": str(exc)}

        return {
            "gateway_status": "ok",
            "role": "gateway",
            "engines": {
                "grounded_sam2": "cuda_native" if self.sam2.has_native_sam2() else "tracked_feathered_fallback",
                "cotracker3": "cuda_native" if self.cotracker.has_native_cotracker3() else "numpy_planar_fallback",
                "realesrgan_2x": "cli_ready" if self.compositor.realesrgan_bin else "lanczos_differential_1080p",
            },
            "heavy_16gb_node_url": self.heavy_node_url,
            "heavy_16gb_node": heavy_status,
            "active_jobs_count": len(self._jobs),
        }

    def save_uploaded_bytes(self, filename: str, data: bytes) -> Dict[str, str]:
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename).name) or "upload.bin"
        uid = uuid.uuid4().hex[:10]
        dest = self.uploads_dir / f"{uid}_{safe_name}"
        dest.write_bytes(data)
        return {"file_id": dest.name, "path": str(dest), "filename": safe_name, "size_bytes": str(len(data))}

    def _emit_progress(self, job_id: str, stage: str, percent: int, message: str, extra: Optional[Dict[str, Any]] = None) -> None:
        evt = {
            "job_id": job_id,
            "timestamp": round(time.time(), 2),
            "stage": stage,
            "percent": percent,
            "message": message,
            **(extra or {}),
        }
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                job["stage"] = stage
                job["percent"] = percent
                job["message"] = message
                job["events_history"].append(evt)
                if stage in ("completed", "failed"):
                    job["status"] = stage
                else:
                    job["status"] = "running"
            subs = list(self._sse_subscribers.get(job_id, []))
        for q in subs:
            q.put(evt)

    def subscribe_sse(self, job_id: str) -> queue.Queue:
        q: queue.Queue = queue.Queue()
        with self._lock:
            for past in self._jobs.get(job_id, {}).get("events_history", []):
                q.put(past)
            self._sse_subscribers.setdefault(job_id, []).append(q)
        return q

    def unsubscribe_sse(self, job_id: str, q: queue.Queue) -> None:
        with self._lock:
            lst = self._sse_subscribers.get(job_id, [])
            if q in lst:
                lst.remove(q)

    def create_job(self, req: Dict[str, Any]) -> Dict[str, Any]:
        video_ref = str(req.get("video_path") or req.get("video_file_id") or "").strip()
        if not video_ref:
            raise ValueError("Provide `video_path` or `video_file_id` (from POST /api/upload).")

        vid_path = Path(video_ref)
        if not vid_path.exists():
            candidate = self.uploads_dir / video_ref
            if candidate.exists():
                vid_path = candidate
            else:
                raise FileNotFoundError(f"Video not found: {video_ref}")

        job_id = uuid.uuid4().hex[:12]
        job_record: Dict[str, Any] = {
            "job_id": job_id,
            "created_at": round(time.time(), 2),
            "status": "queued",
            "stage": "queued",
            "percent": 0,
            "message": "Job queued on Raul's 8GB Gateway.",
            "request": req,
            "source_video_path": str(vid_path.resolve()),
            "sponsor_matched": None,
            "audience_match_note": "",
            "edit_plan": None,
            "final_qa": None,
            "engines_used": {},
            "urls": {
                "status": f"/api/jobs/{job_id}",
                "events_sse": f"/api/jobs/{job_id}/events",
                "original_video": f"/api/jobs/{job_id}/video/original",
                "customized_video": f"/api/jobs/{job_id}/video/customized",
                "placement_preview_jpg": f"/api/jobs/{job_id}/preview.jpg",
            },
            "outputs": {},
            "events_history": [],
            "error": None,
        }
        with self._lock:
            self._jobs[job_id] = job_record

        t = threading.Thread(target=self._execute_job_worker, args=(job_id,), daemon=True)
        t.start()
        return self.get_job_public(job_id)

    def get_job_public(self, job_id: str) -> Dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                raise KeyError(f"Job {job_id} not found")
            return json.loads(json.dumps(job))

    def list_jobs_public(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [
                {
                    "job_id": j["job_id"],
                    "status": j["status"],
                    "stage": j["stage"],
                    "percent": j["percent"],
                    "message": j["message"],
                    "brand_name": (j.get("sponsor_matched") or {}).get("brand_name", ""),
                    "urls": j["urls"],
                }
                for j in sorted(self._jobs.values(), key=lambda x: x["created_at"], reverse=True)
            ]

    def _execute_job_worker(self, job_id: str) -> None:
        try:
            ffmpeg_bin, ffprobe_bin = ensure_ffmpeg()
            with self._lock:
                req = dict(self._jobs[job_id]["request"])
                video_path = Path(self._jobs[job_id]["source_video_path"])

            j_dir = self.jobs_dir / job_id
            j_dir.mkdir(parents=True, exist_ok=True)

            # 1. Resolve Audience Targeting & Sponsor Asset
            self._emit_progress(job_id, "audience_matching", 8, "Matching sponsor to audience & festival stage context...")
            aud_raw = req.get("audience") or {}
            audience = AudienceContext(
                event_or_venue=str(aud_raw.get("event_or_venue", "")),
                location_city=str(aud_raw.get("location_city", "")),
                female_ratio=float(aud_raw.get("female_ratio", 0.5)),
                male_ratio=float(aud_raw.get("male_ratio", 0.5)),
                age_bracket=str(aud_raw.get("age_bracket", "18-30")),
                interests=list(aud_raw.get("interests") or []),
                time_of_day=str(aud_raw.get("time_of_day", "evening")),
            )

            custom_img = str(req.get("brand_image_path") or req.get("brand_image_file_id") or "")
            if custom_img and not Path(custom_img).exists() and (self.uploads_dir / custom_img).exists():
                custom_img = str((self.uploads_dir / custom_img).resolve())

            # The brief is usually Romanian: the local model (LM Studio) rewrites it as one English instruction, which
            # the catalog's keyword routing and the planner both read. Model off -> the original text goes through.
            brand_request = str(req.get("brand_request", "")).strip()
            if brand_request and not req.get("sponsor_id"):
                self._emit_progress(job_id, "audience_matching", 8, f"Local {LLM_LABEL}: brief -> English placement prompt...")
                english = local_llm.english_placement_prompt(str(req.get("brand_name", "")), brand_request)
                with self._lock:
                    self._jobs[job_id]["brief_prompt"] = {"original": brand_request, "english": english,
                                                          "by": f"{LLM_LABEL} (local)" if english else None}
                brand_request = english or brand_request

            sponsor, match_note = self.catalog.match_for_audience(
                audience=audience,
                explicit_sponsor_id=str(req.get("sponsor_id", "")),
                custom_brand_request=brand_request,
                custom_brand_name=str(req.get("brand_name", "")),
                custom_image_path=custom_img,
                custom_real_height_cm=(
                    float(req["real_height_cm"]) if req.get("real_height_cm") is not None else None
                ),
            )
            with self._lock:
                self._jobs[job_id]["sponsor_matched"] = dataclasses.asdict(sponsor)
                self._jobs[job_id]["audience_match_note"] = match_note

            # 2. Local Video Deconstruction on Raul's Laptop (ZERO 1080p Wi-Fi upload!)
            self._emit_progress(job_id, "scene_analysis", 18, "Scanning scenes, shot cuts & speech profile locally on 8GB Gateway...")
            meta = probe_video(video_path, ffprobe_bin)
            audio_bins, silences = analyze_audio_timeline(video_path, meta, ffmpeg_bin)
            cuts = detect_scene_cuts(video_path, ffmpeg_bin)
            subs = extract_subtitles(video_path, meta, ffmpeg_bin)
            vis_samples = sample_visual_timeline(
                video_path, ffmpeg_bin, interval_sec=choose_sample_interval(meta.duration), keep_thumbs=True
            )
            scenes = build_continuous_scenes(meta, cuts, vis_samples, audio_bins, subs)

            sb_path = render_storyboard_sheet(
                vis_samples, cuts, silences, j_dir / "overview_storyboard.jpg",
                title=f"Job {job_id}: {video_path.name} ({fmt_ts(meta.duration)})",
            )
            sb_b64 = base64.b64encode(sb_path.read_bytes()).decode("ascii") if sb_path else ""
            # One full-size frame from the most suitable scene: the VLM reads mask coordinates off this,
            # not off the contact sheet's thumbnails (which gave boxes covering the whole frame).
            best_scene = max(scenes, key=lambda s: s.suitability_score) if scenes else None
            key_t = (best_scene.start_sec + best_scene.end_sec) / 2 if best_scene else meta.duration / 2
            key_frame = extract_single_frame(ffmpeg_bin, video_path, key_t, j_dir / "key_frame.jpg")

            candidate_frames_payload: List[Dict[str, Any]] = []
            if sponsor.placement_mode == "surface_object":
                sampled = sample_candidate_frames(
                    video_path=video_path,
                    out_dir=j_dir / "candidate_frames",
                    cuts=cuts,
                    max_candidates=16,
                )
                for cf in sampled:
                    candidate_frames_payload.append(
                        {
                            "frame_index": int(cf["frame_index"]),
                            "time_sec": float(cf["time_sec"]),
                            "jpeg_b64": base64.b64encode(Path(cf["path"]).read_bytes()).decode("ascii"),
                        }
                    )

            # 3. Call Your 16 GB Heavy Node for VLM Compliance + Edit Plan JSON (~250 KB payload!)
            self._emit_progress(
                job_id, "vlm_compliance_and_planning", 32,
                f"Brand safety & edit plan for '{sponsor.brand_name}' "
                f"({'Gemini director' if self.cloud else 'VLM on the 16GB node'})..."
            )
            plan_payload = {
                "job_id": job_id,
                "video_summary": dataclasses.asdict(meta),
                "scenes_summary": [dataclasses.asdict(s) for s in scenes],
                "sponsor": dataclasses.asdict(sponsor),
                "audience": dataclasses.asdict(audience),
                "audience_match_note": match_note,
                "adspot_duration": str(req.get("adspot_duration", "auto")),
                "chunk_size_sec": float(req.get("chunk_size_sec", 15.0)),
                "storyboard_jpeg_b64": sb_b64,
                "key_frame_jpeg_b64": base64.b64encode(key_frame.read_bytes()).decode("ascii"),
                "key_frame_time_sec": round(key_t, 2),
                "candidate_frames": candidate_frames_payload,
            }
            if self.cloud:
                edit_plan = gemini_cloud.plan_and_comply(plan_payload)
            else:
                r_plan = self.http.post(f"{self.heavy_node_url}/v1/plan_and_comply", json=plan_payload, timeout=240)
                r_plan.raise_for_status()
                edit_plan = r_plan.json()

            # Allow explicit pipeline override from UI (`pipeline_mode`: "auto" | "cotracker_2d_fast" | "wan21_vace_3d")
            req_pipe = str(req.get("pipeline_mode", "auto")).lower()
            if req_pipe in ("cotracker_2d_fast", "wan21_vace_3d") and not self.cloud:
                edit_plan["routing_pipeline"] = req_pipe

            with self._lock:
                self._jobs[job_id]["edit_plan"] = edit_plan

            if not edit_plan["compliance"]["approved"]:
                raise RuntimeError(f"Video failed Brand Safety Compliance: {edit_plan['compliance']['notes']}")

            chunks = edit_plan["chunks_30s"]
            bbox_norm = edit_plan["mask_bbox_norm"]
            routing = edit_plan["routing_pipeline"]
            brand_png = Path(sponsor.reference_image_path) if (sponsor.reference_image_path and Path(sponsor.reference_image_path).exists()) else None
            wan_w, wan_h = compute_wan21_resolution(meta.width, meta.height, tier="480p")

            edited_native_chunks: List[tuple[Path, float]] = []
            prev_last_frame_b64: Optional[str] = None
            preview_jpg_saved: Optional[Path] = None
            vace_driver_used = routing

            # 4. Iterative 30s + 30s + ... Multi-Chunk Loop!
            for idx, ch in enumerate(chunks, start=1):
                c_id = ch["chunk_id"]
                c_start = float(ch["start_sec"])
                c_dur = float(ch["duration_sec"])
                c_dir = j_dir / c_id
                c_dir.mkdir(parents=True, exist_ok=True)

                base_pct = 40 + int(42 * (idx - 1) / max(1, len(chunks)))
                src_chunk_native = extract_video_clip(
                    ffmpeg_bin, video_path, c_start, c_dur, c_dir / "source_native.mp4"
                )

                if idx == 1:
                    f0 = extract_single_frame(ffmpeg_bin, src_chunk_native, 0.0, c_dir / "first_frame.png")
                    _, preview_jpg_saved = render_vace_mask_and_preview(
                        base_frame_png=f0,
                        bbox_norm=bbox_norm,
                        mask_out_png=c_dir / "static_mask.png",
                        preview_out_jpg=j_dir / "placement_preview.jpg",
                        chunk_label=f"Chunk 1/{len(chunks)} [{fmt_ts(c_start)}-{fmt_ts(c_start+c_dur)}]",
                        target_subject=edit_plan["grounded_sam2_prompt"],
                        brand_request=f"{sponsor.brand_name}: {sponsor.campaign_title}",
                    )
                    with self._lock:
                        self._jobs[job_id]["outputs"]["preview_jpg"] = str(preview_jpg_saved)

                if routing == "gemini_omni_cloud":
                    # Gemini Interactions API: Full Nano Banana 3 anchors + Omni 1.2 Flash direct video edit
                    self._emit_progress(
                        job_id, "wan21_vace_inpainting", base_pct + 8,
                        f"[{c_id} {idx}/{len(chunks)}] Gemini: integrating '{sponsor.brand_name}' ({gemini_cloud.route_label()})..."
                    )
                    edited_native, vace_driver_used = gemini_cloud.edit_chunk(
                        src_chunk_native, c_dir / "edited_native.mp4", c_dir / "gemini", edit_plan["vace_inpaint_prompt"],
                        brand_png,
                        progress=lambda m, _p=base_pct: self._emit_progress(job_id, "wan21_vace_inpainting", _p + 12, m),
                    )
                    with self._lock:
                        self._jobs[job_id]["engines_used"] = {"planner": edit_plan.get("planner_model", ""),
                                                              "generation": vace_driver_used}
                    edited_native_chunks.append((edited_native, c_dur))
                elif routing == "cotracker_2d_fast":
                    # Row 3: Fast 2D Planar Logo Swap 100% locally on Raul's 8GB Laptop!
                    self._emit_progress(
                        job_id, "cotracker3_2d_tracking", base_pct + 8,
                        f"[{c_id} {idx}/{len(chunks)}] Tracking 2D surface & compositing '{sponsor.brand_name}' locally via CoTracker3..."
                    )
                    edited_native, ct_engine = self.cotracker.render_2d_tracked_chunk(
                        source_chunk_mp4=src_chunk_native,
                        brand_logo_png=brand_png,
                        bbox_norm=bbox_norm,
                        out_edited_mp4=c_dir / "edited_native.mp4",
                        width=meta.width,
                        height=meta.height,
                        fps=meta.fps,
                    )
                    vace_driver_used = ct_engine
                    edited_native_chunks.append((edited_native, c_dur))
                else:
                    # Row 2 (Raul 8GB): Grounded-SAM 2 480p Video Masking
                    self._emit_progress(
                        job_id, "grounded_sam2_masking", base_pct + 4,
                        f"[{c_id} {idx}/{len(chunks)}] Generating video mask for '{edit_plan['grounded_sam2_prompt']}' on 8GB Gateway..."
                    )
                    ctrl_480p, mask_480p, sam_engine = self.sam2.generate_video_mask_480p(
                        source_chunk_mp4=src_chunk_native,
                        grounding_prompt=edit_plan["grounded_sam2_prompt"],
                        seed_bbox_norm=bbox_norm,
                        out_control_480p_mp4=c_dir / "control_480p.mp4",
                        out_mask_480p_mp4=c_dir / "mask_480p.mp4",
                        target_w=wan_w,
                        target_h=wan_h,
                        vace_fps=16,
                    )

                    # Row 4 (Your 16GB Node): Chained 5s Wan 2.1 VACE 1.3B Inpainting (~1.2 MB Wi-Fi payload!)
                    self._emit_progress(
                        job_id, "wan21_vace_inpainting", base_pct + 12,
                        f"[{c_id} {idx}/{len(chunks)}] Running Wan 2.1 VACE 1.3B chained 5s generation on 16GB Node..."
                    )
                    vace_req = {
                        "job_id": job_id,
                        "chunk_id": c_id,
                        "control_video_b64": base64.b64encode(ctrl_480p.read_bytes()).decode("ascii"),
                        "mask_b64": base64.b64encode(mask_480p.read_bytes()).decode("ascii"),
                        "mask_is_video": True,
                        "brand_ref_png_b64": base64.b64encode(brand_png.read_bytes()).decode("ascii") if brand_png else "",
                        "prev_last_frame_png_b64": prev_last_frame_b64 or "",
                        "mask_bbox_norm": bbox_norm,
                        "vace_prompt": edit_plan["vace_inpaint_prompt"],
                        "negative_prompt": edit_plan["vace_negative_prompt"],
                        "width": wan_w,
                        "height": wan_h,
                        "fps": 16,
                    }
                    # Real Wan 2.1 VACE can take far longer than any fixed limit: connect timeout only.
                    r_vace = self.http.post(f"{self.heavy_node_url}/v1/vace/inpaint", json=vace_req, timeout=(10, None))
                    r_vace.raise_for_status()
                    vace_resp = r_vace.json()
                    vace_driver_used = vace_resp.get("driver_used", "wan21_vace")

                    vace_480p_out = c_dir / "vace_edited_480p.mp4"
                    vace_480p_out.write_bytes(base64.b64decode(vace_resp["edited_video_480p_b64"]))

                    # Save last frame of this chunk's VACE output to chain into chunk N+1!
                    last_f_png = extract_single_frame(
                        ffmpeg_bin, vace_480p_out, max(0.0, c_dur - 0.12), c_dir / "vace_last_anchor.png"
                    )
                    prev_last_frame_b64 = base64.b64encode(last_f_png.read_bytes()).decode("ascii")

                    # Row 5 (Raul 8GB): Real-ESRGAN 2x + Differential 1080p Alpha-Masked Composite!
                    self._emit_progress(
                        job_id, "realesrgan_differential_upscale", base_pct + 20,
                        f"[{c_id} {idx}/{len(chunks)}] Differential upscaling masked edit onto untouched {meta.height}p frames..."
                    )
                    edited_native, up_engine = self.compositor.composite_vace_480p_onto_native_chunk(
                        native_source_chunk_mp4=src_chunk_native,
                        vace_edited_480p_mp4=vace_480p_out,
                        mask_480p_mp4=mask_480p,
                        out_native_edited_chunk_mp4=c_dir / "edited_native.mp4",
                        native_w=meta.width,
                        native_h=meta.height,
                        native_fps=meta.fps,
                    )
                    with self._lock:
                        self._jobs[job_id]["engines_used"] = {
                            "masking": sam_engine,
                            "generation": vace_driver_used,
                            "upscale": up_engine,
                        }
                    edited_native_chunks.append((edited_native, c_dur))

            # 5. Splice All Edited 30s Chunks + 100% Original Audio Stream!
            self._emit_progress(job_id, "audio_splice", 88, "Splicing edited 30s chunks into full video with 100% original audio...")
            final_mp4 = self.compositor.splice_chunks_with_original_audio(
                original_full_video=video_path,
                span_start_sec=float(edit_plan["adspot_start_sec"]),
                span_end_sec=float(edit_plan["adspot_end_sec"]),
                edited_native_chunks=edited_native_chunks,
                out_full_video=j_dir / "customized_full_video.mp4",
                width=meta.width,
                height=meta.height,
                fps=meta.fps,
                total_duration=meta.duration,
                has_audio=meta.has_audio,
            )

            # 6. Final VLM QA Check on Your 16 GB Heavy Node
            self._emit_progress(job_id, "final_vlm_qa", 94, "Running post-render VLM QA verification...")
            qa_frame = extract_single_frame(
                ffmpeg_bin,
                edited_native_chunks[0][0],
                edited_native_chunks[0][1] * 0.5,  # mid-chunk: at 1 s a moving camera may not show the product yet
                j_dir / "qa_sample_frame.jpg",
            )
            if self.cloud:
                qa_report = gemini_cloud.final_qa(qa_frame, sponsor.brand_name, edit_plan["vace_inpaint_prompt"])
            r_qa = None if self.cloud else self.http.post(
                f"{self.heavy_node_url}/v1/final_qa",
                json={
                    "job_id": job_id,
                    "brand_name": sponsor.brand_name,
                    "placement_category": edit_plan["placement_category"],
                    "vace_prompt": edit_plan["vace_inpaint_prompt"],
                    "driver_used": vace_driver_used,
                    "sample_frame_jpg_b64": base64.b64encode(qa_frame.read_bytes()).decode("ascii"),
                },
                timeout=120,
            )
            if r_qa is not None:
                qa_report = r_qa.json() if r_qa.status_code == 200 else {
                    "qa_passed": False, "visual_quality_score": 0, "brand_visibility_score": 0,
                    "temporal_seam_notes": f"QA not run: heavy node HTTP {r_qa.status_code}",
                    "recommended_action": "manual_review",
                }

            with self._lock:
                self._jobs[job_id]["final_qa"] = qa_report
                self._jobs[job_id]["outputs"]["customized_video_mp4"] = str(final_mp4)
                self._jobs[job_id]["outputs"]["qa_frame_jpg"] = str(qa_frame)

            self._emit_progress(
                job_id, "completed", 100,
                f"Completed '{sponsor.brand_name}' customization ({edit_plan['total_duration_sec']}s across {len(chunks)} chunk(s))!",
                extra={"urls": self._jobs[job_id]["urls"], "final_qa": qa_report},
            )
        except Exception as exc:
            with self._lock:
                if job_id in self._jobs:
                    self._jobs[job_id]["error"] = str(exc)
            self._emit_progress(job_id, "failed", 100, f"Job failed: {exc}")


# ---------------------------------------------------------------------------
# HTTP / SSE / Video Range-Streaming Server (FastAPI or Zero-Dependency Stdlib)
# ---------------------------------------------------------------------------

def serve_gateway(orch: GatewayOrchestrator, host: str, port: int) -> None:
    """
    Universal CORS-enabled REST + Server-Sent Events (SSE) + HTML5 Byte-Range
    MP4 video server that runs immediately with ZERO extra pip packages!
    """

    class GatewayHTTPHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _cors(self) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Filename, Range")

        def _send_json(self, code: int, payload: Any) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _serve_file(self, file_path: Path, mime: str) -> None:
            if not file_path.exists():
                self._send_json(404, {"error": f"File not ready: {file_path.name}"})
                return
            total = file_path.stat().st_size
            range_hdr = self.headers.get("Range", "")
            start, end = 0, total - 1
            status = 200
            if range_hdr.startswith("bytes="):
                m = re.match(r"bytes=(\d*)-(\d*)", range_hdr)
                if m:
                    if m.group(1):
                        start = int(m.group(1))
                    if m.group(2):
                        end = min(total - 1, int(m.group(2)))
                    status = 206

            length = max(0, end - start + 1)
            self.send_response(status)
            self._cors()
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
            self.send_header("Content-Length", str(length))
            self.end_headers()
            with open(file_path, "rb") as fp:
                fp.seek(start)
                rem = length
                while rem > 0:
                    chunk = fp.read(min(65536, rem))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    rem -= len(chunk)

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            path = urlparse(self.path).path.rstrip("/") or "/"
            if path == "/api/health":
                self._send_json(200, orch.cluster_health())
                return
            if path == "/api/sponsors":
                self._send_json(200, {"sponsors": orch.catalog.list_all()})
                return
            m_sp_img = re.match(r"^/api/sponsors/([^/]+)/image$", path)
            if m_sp_img:
                sp = orch.catalog.get(m_sp_img.group(1))
                if not sp or not sp.reference_image_path:
                    self._send_json(404, {"error": "sponsor image not found"})
                    return
                self._serve_file(Path(sp.reference_image_path), "image/png")
                return

            if path == "/api/jobs":
                self._send_json(200, {"jobs": orch.list_jobs_public()})
                return

            m_job = re.match(r"^/api/jobs/([a-f0-9]+)$", path)
            if m_job:
                try:
                    self._send_json(200, orch.get_job_public(m_job.group(1)))
                except KeyError:
                    self._send_json(404, {"error": "job not found"})
                return

            m_sse = re.match(r"^/api/jobs/([a-f0-9]+)/events$", path)
            if m_sse:
                jid = m_sse.group(1)
                try:
                    orch.get_job_public(jid)
                except KeyError:
                    self._send_json(404, {"error": "job not found"})
                    return

                self.send_response(200)
                self._cors()
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()

                q = orch.subscribe_sse(jid)
                try:
                    while True:
                        try:
                            evt = q.get(timeout=15.0)
                            msg = f"data: {json.dumps(evt)}\n\n".encode("utf-8")
                            self.wfile.write(msg)
                            self.wfile.flush()
                            if evt.get("stage") in ("completed", "failed"):
                                break
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass
                finally:
                    orch.unsubscribe_sse(jid, q)
                    # No Content-Length on SSE: closing the socket is what ends the stream for the client.
                    self.close_connection = True
                return

            m_prev = re.match(r"^/api/jobs/([a-f0-9]+)/preview\.jpg$", path)
            if m_prev:
                job = orch.get_job_public(m_prev.group(1))
                p = Path(job.get("outputs", {}).get("preview_jpg", ""))
                self._serve_file(p, "image/jpeg")
                return

            m_vid = re.match(r"^/api/jobs/([a-f0-9]+)/video/(original|customized)$", path)
            if m_vid:
                job = orch.get_job_public(m_vid.group(1))
                which = m_vid.group(2)
                vp = (
                    Path(job["source_video_path"])
                    if which == "original"
                    else Path(job.get("outputs", {}).get("customized_video_mp4", ""))
                )
                self._serve_file(vp, "video/mp4")
                return

            self._send_json(404, {"error": f"Unknown route {path}"})

        def do_POST(self) -> None:
            path = urlparse(self.path).path.rstrip("/")
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b""

            try:
                if path == "/api/upload":
                    fname = self.headers.get("X-Filename", "upload.mp4")
                    self._send_json(200, orch.save_uploaded_bytes(fname, raw))
                    return

                body = json.loads(raw.decode("utf-8")) if raw else {}
                if path == "/api/sponsors":
                    sp = SponsorAsset(**body)
                    orch.catalog.register(sp)
                    self._send_json(201, dataclasses.asdict(sp))
                    return

                if path == "/api/jobs":
                    created = orch.create_job(body)
                    self._send_json(202, created)
                    return

                self._send_json(404, {"error": f"Unknown POST route {path}"})
            except Exception as exc:
                self._send_json(400, {"error": str(exc)})

        def log_message(self, fmt: str, *args: Any) -> None:
            print(f"[Raul 8GB Gateway] {fmt % args}")

    print(
        f"[Raul 8GB Gateway] Main React UI Gateway listening on http://{host}:{port} "
        f"(Heavy 16GB Node -> {orch.heavy_node_url})"
    )
    ThreadingHTTPServer((host, port), GatewayHTTPHandler).serve_forever()


def main() -> None:
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass
    p = argparse.ArgumentParser(description="Raul's 8 GB Laptop Main API Gateway for React UI")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument(
        "--heavy-node-url",
        default=os.environ.get("HEAVY_NODE_URL", "http://127.0.0.1:8001"),
        help="URL of your 16 GB laptop running heavy_node/server.py (e.g. http://192.168.137.2:8001)",
    )
    p.add_argument("--storage-dir", default="")
    args = p.parse_args()

    orch = GatewayOrchestrator(
        heavy_node_url=args.heavy_node_url,
        storage_dir=Path(args.storage_dir) if args.storage_dir else None,
    )
    serve_gateway(orch, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
