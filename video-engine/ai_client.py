"""Async client for the AI worker (colleague's 16GB server, or mock_ai_server)."""
import base64
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv

from shared.schemas import VACE_FPS, VACE_FRAMES, VACE_H, VACE_W, AnalysisReport, InpaintResponse

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
AI_SERVER = os.environ.get("AI_SERVER_URL", "http://localhost:8001").rstrip("/")
TIMEOUT = 600.0  # VACE renders can take minutes


def _check(r: httpx.Response, what: str) -> dict:
    if r.is_error:
        raise RuntimeError(f"{what} {r.status_code}: {r.text[:500]}")
    return r.json()


async def analyze(proxy_mp4: str, guidelines: str) -> AnalysisReport:
    async with httpx.AsyncClient(timeout=TIMEOUT) as c:
        with open(proxy_mp4, "rb") as v:
            r = await c.post(f"{AI_SERVER}/analyze", data={"guidelines": guidelines}, files={"video": v})
    return AnalysisReport.model_validate(_check(r, "/analyze"))


async def inpaint(video_mp4: str, mask_mp4: str, product_png: str, prompt: str) -> bytes:
    """Returns the inpainted 832x480@16fps x81 patch as mp4 bytes."""
    async with httpx.AsyncClient(timeout=TIMEOUT) as c:
        with open(video_mp4, "rb") as v, open(mask_mp4, "rb") as m, open(product_png, "rb") as p:
            r = await c.post(f"{AI_SERVER}/inpaint", data={"prompt": prompt},
                             files={"video": v, "mask": m, "product": p})
    resp = InpaintResponse.model_validate(_check(r, "/inpaint"))
    if (resp.width, resp.height, resp.fps, resp.num_frames) != (VACE_W, VACE_H, VACE_FPS, VACE_FRAMES):
        raise RuntimeError(f"/inpaint returned {resp.width}x{resp.height}@{resp.fps} x{resp.num_frames}")
    return base64.b64decode(resp.video_b64)
