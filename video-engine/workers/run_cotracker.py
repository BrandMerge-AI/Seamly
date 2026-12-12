"""CoTracker3 worker (runs in envs/venv_cotracker, launched by dispatcher.track_cotracker).

Tracks the plane under a frame-0 box and writes per-frame 4 corners (TL, TR, BR, BL; input-clip
pixels) for tier1_planar. Tracks a grid inside the box and fits a RANSAC homography over the
visible points, so corners survive even when they are occluded or textureless.

    python run_cotracker.py --video proxy_slice.mp4 --box x,y,w,h --out corners.json
"""
import argparse
import json
import time
from pathlib import Path

import cv2
import numpy as np
import torch

ENGINE = Path(__file__).resolve().parents[1]
CKPT = ENGINE / "weights" / "cotracker3_offline.pth"
MODEL_HW = (384, 512)  # CoTracker3's working resolution; resize on CPU so the GPU never sees 720p
WINDOW = 32            # frames per pass (~2.8 GB VRAM in bf16; safe for 8GB laptop GPUs on 40s clips)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--box", required=True, help="x,y,w,h on frame 0")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    x, y, w, h = (float(v) for v in a.box.split(","))

    cap = cv2.VideoCapture(a.video)
    frames = []
    while (ok := cap.read())[0]:
        H, W = ok[1].shape[:2]
        frames.append(cv2.resize(cv2.cvtColor(ok[1], cv2.COLOR_BGR2RGB), MODEL_HW[::-1], interpolation=cv2.INTER_AREA))
    cap.release()
    if not frames:
        raise SystemExit(f"cannot read {a.video}")
    sx, sy = MODEL_HW[1] / W, MODEL_HW[0] / H

    corners0 = np.float32([[x, y], [x + w, y], [x + w, y + h], [x, y + h]])
    gx, gy = np.meshgrid(np.linspace(x + 0.1 * w, x + 0.9 * w, 6), np.linspace(y + 0.1 * h, y + 0.9 * h, 6))
    pts0 = np.clip(np.concatenate([corners0, np.stack([gx.ravel(), gy.ravel()], 1)]).astype(np.float32),
                   [0, 0], [W - 1, H - 1])  # proxy px, clamped to frame bounds

    from cotracker.predictor import CoTrackerPredictor
    model = CoTrackerPredictor(checkpoint=str(CKPT), offline=True, window_len=60).to("cuda").eval()

    T = len(frames)
    tracks = np.zeros((T, len(pts0), 2), np.float32)
    vis = np.zeros((T, len(pts0)), bool)
    tracks[0], vis[0] = pts0 * [sx, sy], True
    s = 0
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        while s < T - 1:
            e = min(s + WINDOW, T)
            clip = torch.from_numpy(np.stack(frames[s:e])).permute(0, 3, 1, 2)[None].float().cuda()
            q = torch.from_numpy(np.concatenate([np.zeros((len(pts0), 1), np.float32), tracks[s]], 1))[None].cuda()
            tr, vi = model(clip, queries=q)
            tracks[s:e], vis[s:e] = tr[0].float().cpu().numpy(), vi[0].float().cpu().numpy() > 0.5
            vis[s] = True
            s = e - 1  # next window starts from this window's last frame
            del clip, q, tr, vi
            torch.cuda.empty_cache()

    tracks /= [sx, sy]  # back to proxy px
    out, Hm = [], np.eye(3)
    for t in range(T):
        v = vis[t]
        if v.sum() >= 8:
            Hn, inl = cv2.findHomography(pts0[v], tracks[t][v], cv2.RANSAC, 3.0)
            if Hn is not None and inl.mean() >= 0.5:
                Hm = Hn
        out.append(cv2.perspectiveTransform(corners0[None], Hm)[0].round(2).tolist())
    Path(a.out).write_text(json.dumps({"width": W, "height": H, "frames": T, "corners": out,
                                       "peak_vram_mb": round(torch.cuda.max_memory_allocated() / 2**20)}))
    print(f"cotracker: {T} frames, peak VRAM {torch.cuda.max_memory_allocated() / 2**20:.0f} MB")


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"done in {time.time() - t0:.1f}s")
