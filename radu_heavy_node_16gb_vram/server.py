#!/usr/bin/env python3
"""
Heavy 16 GB GPU Worker Server (`radu_heavy_node_16gb_vram/server.py` on port :8001)
=========================================================================

Runs on YOUR 16 GB VRAM laptop. Raul's 8 GB Gateway calls ONLY this lightweight
JSON API over LAN / Mobile Hotspot (sending ~250 KB storyboards and ~1.2 MB 480p
video chunks so even terrible venue Wi-Fi stays fast!):

  - GET  /health               -> Reports LM Studio VLM, GPU free VRAM, & Wan 2.1 VACE readiness
  - POST /v1/plan_and_comply   -> Row 1: Brand safety compliance + Audience/Festival sponsor edit plan
  - POST /v1/vace/inpaint      -> Row 4: Chained 5s Wan 2.1 VACE 1.3B 480p inpainting
  - POST /v1/final_qa          -> Row 1: Post-render VLM QA score

Zero-Wi-Fi Resilient: Uses FastAPI + Uvicorn if installed, and automatically
falls back to Python's built-in `ThreadingHTTPServer` if `fastapi` isn't installed!
"""

from __future__ import annotations

import argparse
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from typing import Any, Dict

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from radu_heavy_node_16gb_vram.vace_runner import Wan21VACERunner
from radu_heavy_node_16gb_vram.vlm_director import VLMDirector
from radu_heavy_node_16gb_vram.vram_guard import query_gpu_vram_mb
from shared.schemas import AudienceContext, SponsorAsset


class HeavyNodeService:
    def __init__(
        self,
        lm_studio_url: str = "http://127.0.0.1:1234",
        vlm_model: str = "auto",
        vace_driver: str = "auto",
        wan_model_path: str = "",
        comfyui_url: str = "http://127.0.0.1:8188",
    ):
        self.director = VLMDirector(lm_studio_url=lm_studio_url, preferred_model=vlm_model)
        self.vace = Wan21VACERunner(
            driver=vace_driver,
            wan_model_path=wan_model_path,
            comfyui_url=comfyui_url,
        )
        self.work_dir = Path(tempfile.gettempdir()) / "radu_heavy_node_16gb_vram_work"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        # Serialize GPU jobs across concurrent HTTP callers so VLM loads and Wan diffusion never collide on 16 GB VRAM
        self._gpu_lock = threading.Lock()

    def health(self) -> Dict[str, Any]:
        vram = query_gpu_vram_mb()
        try:
            models = [m.get("id") for m in self.director.client.list_models_detailed()]
            lms_ok = True
        except Exception:
            models = []
            lms_ok = False
        return {
            "status": "ok",
            "role": "heavy_gpu_node_16gb",
            "gpu_vram": vram,
            "lm_studio_online": lms_ok,
            "lm_studio_models": models,
            **self._planner_info(lms_ok),
            "active_vace_driver": self.vace.resolve_active_driver(),
            "wan_model_path": self.vace.wan_model_path or "(awaiting path / standby preview active)",
        }

    def _planner_info(self, lms_ok: bool) -> Dict[str, Any]:
        """Which model plans/QAs and whether it can see frames: without vision the mask box is guessed blind."""
        if not lms_ok:
            return {"planner_model": None, "planner_has_vision": False}
        try:
            model_id, is_vlm = self.director._pick_model_id(prefer_vision_for_qa=True)
        except Exception as exc:
            return {"planner_model": None, "planner_has_vision": False, "planner_error": str(exc)[:200]}
        return {"planner_model": model_id, "planner_has_vision": is_vlm,
                "planner_preference": self.director.preferred_model,
                "gpu_offload": os.environ.get("LMS_GPU_OFFLOAD", "max")}

    def handle_plan_and_comply(self, body: Dict[str, Any]) -> Dict[str, Any]:
        with self._gpu_lock:
            return self._handle_plan_and_comply_locked(body)

    def _handle_plan_and_comply_locked(self, body: Dict[str, Any]) -> Dict[str, Any]:
        job_id = str(body["job_id"])
        sponsor = SponsorAsset(**body["sponsor"])
        audience = AudienceContext(**body.get("audience", {}))
        if body.get("reference_image_png_b64"):  # the gateway's own path doesn't exist on this machine
            ref = self.work_dir / f"{job_id}_product.png"
            ref.write_bytes(base64.b64decode(body["reference_image_png_b64"]))
            sponsor.reference_image_path = str(ref)
        sb_path = None
        if body.get("storyboard_jpeg_b64"):
            sb_path = self.work_dir / f"{job_id}_storyboard.jpg"
            sb_path.write_bytes(base64.b64decode(body["storyboard_jpeg_b64"]))
        key_path = None
        if body.get("key_frame_jpeg_b64"):
            key_path = self.work_dir / f"{job_id}_key_frame.jpg"
            key_path.write_bytes(base64.b64decode(body["key_frame_jpeg_b64"]))

        cand_frames = []
        for idx, cf in enumerate(body.get("candidate_frames") or []):
            if cf.get("jpeg_b64"):
                f_idx = int(cf.get("frame_index", idx))
                cf_path = self.work_dir / f"{job_id}_cand_{idx:02d}_f{f_idx}.jpg"
                cf_path.write_bytes(base64.b64decode(cf["jpeg_b64"]))
                cand_frames.append(
                    {
                        "frame_index": f_idx,
                        "time_sec": float(cf.get("time_sec", 0.0)),
                        "path": cf_path,
                    }
                )

        plan = self.director.plan_and_check_compliance(
            job_id=job_id,
            video_summary=body["video_summary"],
            scenes_summary=body["scenes_summary"],
            sponsor=sponsor,
            audience=audience,
            audience_match_note=str(body.get("audience_match_note", "")),
            requested_duration=str(body.get("adspot_duration", "auto")),
            chunk_size_sec=float(body.get("chunk_size_sec", 15.0)),
            storyboard_temp_path=sb_path,
            key_frame_path=key_path,
            key_frame_time_sec=body.get("key_frame_time_sec"),
            candidate_frames=cand_frames or None,
            video_path=body.get("video_path"),
        )
        return plan.to_dict()

    def handle_vace_inpaint(self, body: Dict[str, Any]) -> Dict[str, Any]:
        with self._gpu_lock:
            return self._handle_vace_inpaint_locked(body)

    def _handle_vace_inpaint_locked(self, body: Dict[str, Any]) -> Dict[str, Any]:
        job_id = str(body["job_id"])
        chunk_id = str(body["chunk_id"])
        job_dir = self.work_dir / job_id / chunk_id
        job_dir.mkdir(parents=True, exist_ok=True)

        ctrl_path = job_dir / "control_480p.mp4"
        ctrl_path.write_bytes(base64.b64decode(body["control_video_b64"]))

        mask_ext = ".mp4" if body.get("mask_is_video") else ".png"
        mask_path = job_dir / f"mask_480p{mask_ext}"
        mask_path.write_bytes(base64.b64decode(body["mask_b64"]))

        ref_path = None
        if body.get("brand_ref_png_b64"):
            ref_path = job_dir / "brand_ref.png"
            ref_path.write_bytes(base64.b64decode(body["brand_ref_png_b64"]))

        prev_anchor = None
        if body.get("prev_last_frame_png_b64"):
            prev_anchor = job_dir / "prev_last_frame.png"
            prev_anchor.write_bytes(base64.b64decode(body["prev_last_frame_png_b64"]))

        out_mp4 = job_dir / "vace_edited_480p.mp4"
        edited_path, driver_used = self.vace.inpaint_chunk_480p(
            control_video_path=ctrl_path,
            mask_video_or_png_path=mask_path,
            brand_ref_png_path=ref_path,
            bbox_norm=list(body.get("mask_bbox_norm") or [0.60, 0.55, 0.85, 0.88]),
            vace_prompt=str(body.get("vace_prompt", "")),
            negative_prompt=str(body.get("negative_prompt", "")),
            out_video_path=out_mp4,
            prev_chunk_last_frame_path=prev_anchor,
            target_w=int(body.get("width", 832)),
            target_h=int(body.get("height", 480)),
            fps=int(body.get("fps", 16)),
        )
        return {
            "job_id": job_id,
            "chunk_id": chunk_id,
            "driver_used": driver_used,
            "edited_video_480p_b64": base64.b64encode(edited_path.read_bytes()).decode("ascii"),
        }

    def handle_final_qa(self, body: Dict[str, Any]) -> Dict[str, Any]:
        with self._gpu_lock:
            return self._handle_final_qa_locked(body)

    def _handle_final_qa_locked(self, body: Dict[str, Any]) -> Dict[str, Any]:
        job_id = str(body.get("job_id", "qa"))
        frame_path = None
        if body.get("sample_frame_jpg_b64"):
            frame_path = self.work_dir / f"{job_id}_qa_frame.jpg"
            frame_path.write_bytes(base64.b64decode(body["sample_frame_jpg_b64"]))

        qa = self.director.run_final_qa(
            brand_name=str(body.get("brand_name", "Sponsor")),
            placement_category=str(body.get("placement_category", "surface_object")),
            vace_prompt=str(body.get("vace_prompt", "")),
            sample_frame_path=frame_path,
            driver_used=str(body.get("driver_used", "wan21_vace")),
        )
        return qa.to_dict()


def run_server(service: HeavyNodeService, host: str, port: int, force_stdlib: bool = False) -> None:
    if not force_stdlib:
        try:
            from fastapi import Body, FastAPI  # type: ignore
            from fastapi.middleware.cors import CORSMiddleware  # type: ignore
            import uvicorn  # type: ignore

            app = FastAPI(title="Heavy 16GB GPU Worker (VLM + Wan 2.1 VACE 1.3B)", version="2.0.0")
            app.add_middleware(
                CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
            )

            @app.get("/health")
            def _health() -> Dict[str, Any]:
                return service.health()

            @app.post("/v1/plan_and_comply")
            def _plan(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
                return service.handle_plan_and_comply(payload)

            @app.post("/v1/vace/inpaint")
            def _inpaint(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
                return service.handle_vace_inpaint(payload)

            @app.post("/v1/final_qa")
            def _qa(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
                return service.handle_final_qa(payload)

            print(f"[Heavy 16GB Node] Starting FastAPI server on http://{host}:{port} (Swagger: /docs)")
            uvicorn.run(app, host=host, port=port)
            return
        except ImportError:
            print("[Heavy 16GB Node] FastAPI not installed; using built-in zero-dependency HTTP server.")

    class _Handler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, data: Dict[str, Any]) -> None:
            raw = json.dumps(data).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(raw)

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "*")
            self.end_headers()

        def do_GET(self) -> None:
            if self.path.startswith("/health"):
                self._send_json(200, service.health())
            else:
                self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
            try:
                if self.path == "/v1/plan_and_comply":
                    self._send_json(200, service.handle_plan_and_comply(body))
                elif self.path == "/v1/vace/inpaint":
                    self._send_json(200, service.handle_vace_inpaint(body))
                elif self.path == "/v1/final_qa":
                    self._send_json(200, service.handle_final_qa(body))
                else:
                    self._send_json(404, {"error": f"unknown endpoint {self.path}"})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})

        def log_message(self, fmt: str, *args: Any) -> None:
            print(f"[Heavy 16GB HTTP] {fmt % args}")

    class _ExclusiveHTTPServer(ThreadingHTTPServer):
        # On Windows SO_REUSEADDR lets two processes bind :8001 simultaneously, silently shadowing the newer server.
        allow_reuse_address = os.name != "nt"

    print(f"[Heavy 16GB Node] Listening on http://{host}:{port} (zero-dependency HTTP mode)")
    _ExclusiveHTTPServer((host, port), _Handler).serve_forever()


def main() -> None:
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass
    p = argparse.ArgumentParser(description="16 GB Laptop Heavy GPU Worker (VLM + Wan 2.1 VACE 1.3B)")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8001)
    p.add_argument("--lm-studio-url", default=os.environ.get("LM_STUDIO_URL", "http://127.0.0.1:1234"))
    p.add_argument("--vlm-model", default=os.environ.get("VLM_MODEL", "auto"),
                   help="LM Studio model: 'auto', or any part of its id as /health lists it (e.g. '35b', "
                        "'supergemma4'). Default: env VLM_MODEL, else auto (prefers qwen3-vl-8b).")
    p.add_argument("--vace-driver", default="auto", choices=["auto", "diffusers", "comfyui", "preview"])
    p.add_argument("--wan-model-path", default=os.environ.get("WAN_VACE_MODEL_PATH", ""))
    p.add_argument("--comfyui-url", default="http://127.0.0.1:8188")
    p.add_argument("--stdlib-server", action="store_true")
    args = p.parse_args()

    svc = HeavyNodeService(
        lm_studio_url=args.lm_studio_url,
        vlm_model=args.vlm_model,
        vace_driver=args.vace_driver,
        wan_model_path=args.wan_model_path,
        comfyui_url=args.comfyui_url,
    )
    run_server(svc, host=args.host, port=args.port, force_stdlib=args.stdlib_server)


if __name__ == "__main__":
    main()
