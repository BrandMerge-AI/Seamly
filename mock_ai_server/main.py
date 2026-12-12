"""Mock AI worker implementing the shared contract. Run from repo root:
    uvicorn mock_ai_server.main:app --port 8001
"""
import base64
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, UploadFile

from shared.schemas import (VACE_FPS, VACE_FRAMES, VACE_H, VACE_W, AnalysisReport, BBox,
                            EditTier, InpaintResponse, Segment)

app = FastAPI(title="Mock AI Worker")


def _save(upload: UploadFile, d: str, name: str) -> str:
    p = str(Path(d) / name)
    Path(p).write_bytes(upload.file.read())
    return p


def _read_video(path: str) -> tuple[list[np.ndarray], float]:
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    frames = []
    while (ok := cap.read())[0]:
        frames.append(ok[1])
    cap.release()
    return frames, fps


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/analyze", response_model=AnalysisReport)
def analyze(video: UploadFile = File(...), guidelines: str = Form("")):
    with tempfile.TemporaryDirectory() as d:
        cap = cv2.VideoCapture(_save(video, d, "proxy.mp4"))
        w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps, n = cap.get(cv2.CAP_PROP_FPS), cap.get(cv2.CAP_PROP_FRAME_COUNT)
        cap.release()
    if not w or not fps:
        raise HTTPException(400, "unreadable video")
    dur = n / fps
    start = min(1.0, max(0.0, dur - 5))
    return AnalysisReport(
        compliant=True,
        issues=[] if dur <= 40 else ["video longer than 40s"],
        segments=[Segment(start_sec=start, end_sec=min(dur, start + 5), label="table surface",
                          bbox=BBox(x=w // 3, y=h // 3, w=w // 4, h=h // 4),
                          suggested_tier=EditTier.INPAINT, confidence=0.87)],
        proxy_width=w, proxy_height=h, duration_sec=dur)


@app.post("/inpaint", response_model=InpaintResponse)
def inpaint(video: UploadFile = File(...), mask: UploadFile = File(...),
            product: UploadFile = File(...), prompt: str = Form(...)):
    t0 = time.time()
    with tempfile.TemporaryDirectory() as d:
        frames, fps = _read_video(_save(video, d, "patch.mp4"))
        masks, _ = _read_video(_save(mask, d, "mask.mp4"))
        prod = cv2.imdecode(np.frombuffer(product.file.read(), np.uint8), cv2.IMREAD_UNCHANGED)
        for name, fr in (("video", frames), ("mask", masks)):
            if len(fr) != VACE_FRAMES or fr[0].shape[:2] != (VACE_H, VACE_W):
                raise HTTPException(422, f"{name} must be {VACE_W}x{VACE_H}x{VACE_FRAMES}, got "
                                         f"{fr[0].shape[1] if fr else 0}x{fr[0].shape[0] if fr else 0}x{len(fr)}")
        if round(fps) != VACE_FPS:
            raise HTTPException(422, f"video must be {VACE_FPS}fps, got {fps}")
        if prod is None:
            raise HTTPException(422, "product is not an image")
        if prod.ndim == 2:
            prod = cv2.cvtColor(prod, cv2.COLOR_GRAY2BGRA)
        elif prod.shape[2] == 3:
            prod = cv2.cvtColor(prod, cv2.COLOR_BGR2BGRA)

        time.sleep(2)  # pretend to be VACE

        out = str(Path(d) / "out.mp4")
        vw = cv2.VideoWriter(out, cv2.VideoWriter_fourcc(*"mp4v"), VACE_FPS, (VACE_W, VACE_H))
        for f, m in zip(frames, masks):
            ys, xs = np.nonzero(m[..., 0] > 127)
            if len(xs):  # paste the product, fitted into the mask's box
                x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
                p = cv2.resize(prod, (x1 - x0, y1 - y0))
                a = p[..., 3:4] / 255.0
                f[y0:y1, x0:x1] = (p[..., :3] * a + f[y0:y1, x0:x1] * (1 - a)).astype(np.uint8)
            vw.write(f)
        vw.release()
        b64 = base64.b64encode(Path(out).read_bytes()).decode()
    return InpaintResponse(width=VACE_W, height=VACE_H, fps=VACE_FPS, num_frames=VACE_FRAMES,
                           prompt=prompt, elapsed_sec=round(time.time() - t0, 2), video_b64=b64)
