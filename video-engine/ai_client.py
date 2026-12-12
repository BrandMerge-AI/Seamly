"""Async client for the heavy node (radu_heavy_node_16gb_vram/server.py): JSON bodies, binaries as base64.
Contract: docs/PIPELINE.md §4. Locally, run the same server with `--vace-driver preview` as the stand-in.
"""
import asyncio
import base64
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv

from shared.schemas import VACE_FPS, VACE_H, VACE_W
from slicer import probe

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
AI_SERVER = os.environ.get("AI_SERVER_URL", "http://127.0.0.1:8001").rstrip("/")
PLAN_TIMEOUT = float(os.environ.get("AI_TIMEOUT_SEC", "1800"))  # loads the planner model; up to 4 model calls
# R5: the heavy node runs one GPU job at a time (Qwen-VL and Wan can't share 16 GB). Every call holds this.
HEAVY_LOCK = asyncio.Lock()


def b64(path: str | Path) -> str:
    return base64.b64encode(Path(path).read_bytes()).decode("ascii")


async def _post(route: str, body: dict, timeout) -> dict:
    async with HEAVY_LOCK, httpx.AsyncClient(timeout=timeout) as c:
        r = await c.post(f"{AI_SERVER}{route}", json=body)
    if r.is_error:
        raise RuntimeError(f"heavy node {route} {r.status_code}: {r.text[:500]}")
    return r.json()


async def health() -> dict:
    async with httpx.AsyncClient(timeout=5) as c:
        r = await c.get(f"{AI_SERVER}/health")
    r.raise_for_status()
    return r.json()


async def plan_and_comply(body: dict) -> dict:
    """§4.1 -> EditPlanJSON dict."""
    return await _post("/v1/plan_and_comply", body, PLAN_TIMEOUT)


async def vace_inpaint(job_id: str, chunk_id: str, video_mp4: str, mask_mp4: str, product_png: str, prompt: str,
                       out_mp4: str, negative_prompt: str = "", anchor_png: str | None = None,
                       mask_bbox_norm: list[float] | None = None) -> str:
    """§4.2: one Tier 2 chunk (832x480 @16fps, N frames) -> same size and N frames written to out_mp4.
    Returns the heavy node's driver_used ('preview_compositor...' = no Wan ran)."""
    n = probe(video_mp4)["nb_frames"]
    body = {"job_id": job_id, "chunk_id": chunk_id, "control_video_b64": b64(video_mp4),
            "mask_b64": b64(mask_mp4), "mask_is_video": True, "brand_ref_png_b64": b64(product_png),
            "prev_last_frame_png_b64": b64(anchor_png) if anchor_png else "",
            "mask_bbox_norm": mask_bbox_norm or [0.25, 0.25, 0.75, 0.75], "vace_prompt": prompt,
            "negative_prompt": negative_prompt, "width": VACE_W, "height": VACE_H, "fps": VACE_FPS}
    # Real Wan takes minutes per chunk: bound only the connect.
    resp = await _post("/v1/vace/inpaint", body, httpx.Timeout(None, connect=10))
    Path(out_mp4).write_bytes(base64.b64decode(resp["edited_video_480p_b64"]))
    got = probe(out_mp4)
    if (got["width"], got["height"], got["nb_frames"]) != (VACE_W, VACE_H, n):
        raise RuntimeError(f"/v1/vace/inpaint returned {got['width']}x{got['height']} x{got['nb_frames']}, "
                           f"sent {VACE_W}x{VACE_H} x{n}")
    return str(resp.get("driver_used", "unknown"))


async def final_qa(body: dict) -> dict:
    """§4.3 -> FinalQAReport dict. Never raises: QA must not block delivery (R7: no invented pass)."""
    try:
        return await _post("/v1/final_qa", body, 180)
    except Exception as e:
        return {"qa_passed": False, "visual_quality_score": 0, "brand_visibility_score": 0,
                "temporal_seam_notes": f"QA not run: {e}"[:500], "recommended_action": "manual_review"}
