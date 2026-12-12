"""
Tracked object placement for real footage: put the sponsor's own product image (exact logo) on a surface.

Generative inpainting (Wan VACE) melts logos within seconds, so a real brand is composited, not generated:
  1. track the surface around the placement with OpenCV optical flow + RANSAC similarity (move, scale, roll);
     people walking past are outliers and are rejected;
  2. stand the product on the tracked base point, scaled with the camera;
  3. match it to the shot: contact shadow, exposure follows the surface, sun tint, softness and grain.
Not handled: something passing *in front of* the product (needs a person mask).
"""

from __future__ import annotations

from typing import List, Tuple

import cv2
import numpy as np
from PIL import Image


def track_similarity(frames: List[np.ndarray], box: Tuple[int, int, int, int]) -> List[np.ndarray]:
    """2x3 transforms mapping frame-0 coordinates to each frame, from features inside `box` (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = box
    roi = np.zeros(frames[0].shape[:2], np.uint8)
    roi[y0:y1, x0:x1] = 255
    prev = cv2.cvtColor(frames[0], cv2.COLOR_RGB2GRAY)
    pts = cv2.goodFeaturesToTrack(prev, 200, 0.01, 6, mask=roi)
    if pts is None:
        return [np.eye(2, 3)] * len(frames)
    p0 = pts.copy()  # each point's frame-0 position
    out = [np.eye(2, 3)]
    m = np.eye(2, 3)
    for f in frames[1:]:
        g = cv2.cvtColor(f, cv2.COLOR_RGB2GRAY)
        nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev, g, pts, None, winSize=(21, 21), maxLevel=3)
        back, st2, _ = cv2.calcOpticalFlowPyrLK(g, prev, nxt, None, winSize=(21, 21), maxLevel=3)
        ok = (st[:, 0] == 1) & (st2[:, 0] == 1) & (np.linalg.norm(back - pts, axis=2)[:, 0] < 1.0)
        if ok.sum() >= 6:
            est, inl = cv2.estimateAffinePartial2D(p0[ok], nxt[ok], method=cv2.RANSAC, ransacReprojThreshold=2.0)
            if est is not None:
                m = est
                keep = np.flatnonzero(ok)[inl[:, 0] == 1]
                p0, pts = p0[keep], nxt[keep]
        if len(pts) < 30:  # re-seed around where the box is now; new points' frame-0 position via the inverse
            c = cv2.transform(np.float32([[[x0, y0]], [[x1, y1]]]), m)[:, 0]
            roi[:] = 0
            roi[max(0, int(c[:, 1].min())):int(c[:, 1].max()), max(0, int(c[:, 0].min())):int(c[:, 0].max())] = 255
            new = cv2.goodFeaturesToTrack(g, 200, 0.01, 6, mask=roi)
            if new is not None:
                pts = np.concatenate([pts, new])
                p0 = np.concatenate([p0, cv2.transform(new, cv2.invertAffineTransform(m))])
        out.append(m.copy())
        prev = g
    return out


def composite_object(
    frames: List[np.ndarray],
    obj_rgba: Image.Image,
    base_xy: Tuple[float, float],
    height_px: float,
    transforms: List[np.ndarray],
) -> List[np.ndarray]:
    """Stand `obj_rgba` (trimmed to its alpha) with its bottom-centre on `base_xy` (frame-0 coords)."""
    obj = obj_rgba.crop(obj_rgba.split()[3].getbbox())
    h0, w0 = frames[0].shape[:2]
    # Sun tint: pull the product's white point toward the shot's average colour (gently).
    mean = frames[0].reshape(-1, 3).mean(0)
    tint = (mean / mean.mean()) ** 0.35
    lum0 = None
    rng = np.random.default_rng(0)
    out = []
    for f, m in zip(frames, transforms):
        s = float(np.hypot(m[0, 0], m[1, 0]))
        ang = float(np.degrees(np.arctan2(m[1, 0], m[0, 0])))
        bx, by = cv2.transform(np.float32([[base_xy]]), m)[0, 0]
        h = max(8, int(round(height_px * s)))
        w = max(4, int(round(obj.width * h / obj.height)))
        o = np.asarray(obj.resize((w, h), Image.Resampling.LANCZOS), np.float32)
        # Exposure follows the surface under the product (frame 0 = reference).
        y_a, x_a = int(np.clip(by, 0, h0 - 1)), int(np.clip(bx, 0, w0 - 1))
        patch = f[max(0, y_a - 6):y_a + 6, max(0, x_a - w):x_a + w]
        lum = float(patch.mean()) if patch.size else 128.0
        lum0 = lum0 or lum
        o[..., :3] = np.clip(o[..., :3] * tint * (lum / lum0) ** 0.5, 0, 255)

        # Contact shadow: soft dark ellipse under the base.
        shadow = np.zeros((h0, w0), np.float32)
        cv2.ellipse(shadow, (int(bx), int(by)), (int(w * 0.7), max(2, int(w * 0.18))), ang, 0, 360, 1.0, -1)
        shadow = cv2.GaussianBlur(shadow, (0, 0), max(1.0, w * 0.15)) * 0.55
        # Product, rotated with the camera roll about its base.
        mm = cv2.getRotationMatrix2D((w / 2, h), -ang, 1.0)
        mm[:, 2] += (bx - w / 2, by - h)
        canvas = cv2.warpAffine(o, mm, (w0, h0), flags=cv2.INTER_LINEAR, borderValue=0)
        # Match the footage's softness, then its grain.
        canvas = cv2.GaussianBlur(canvas, (0, 0), 0.7)
        a = canvas[..., 3:4] / 255.0
        fr = f.astype(np.float32) * (1 - shadow[..., None])
        fr = fr * (1 - a) + canvas[..., :3] * a
        fr += rng.normal(0, 2.0, fr.shape).astype(np.float32) * a
        out.append(np.clip(fr, 0, 255).astype(np.uint8))
    return out
