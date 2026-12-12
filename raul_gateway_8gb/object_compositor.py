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

from typing import List, Optional, Sequence, Tuple, Union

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


def track_to_reference(
    ref: np.ndarray, frames: List[np.ndarray], box: Tuple[int, int, int, int], min_inliers: int = 10
) -> List[Optional[np.ndarray]]:
    """Per frame, the 2x3 similarity mapping `ref` coordinates into it, from features of `box` in `ref`; None where
    the surface is not found. Matching every frame to one reference survives cuts and whip-pans and cannot drift;
    jitter is smoothed within each run of found frames."""
    sift = cv2.SIFT_create()  # ORB found the ledge in 1 shot of 18; SIFT copes with the scale/angle change between shots
    x0, y0, x1, y1 = box
    mask = np.zeros(ref.shape[:2], np.uint8)
    mask[y0:y1, x0:x1] = 255
    kr, dr = sift.detectAndCompute(cv2.cvtColor(ref, cv2.COLOR_RGB2GRAY), mask)
    bf = cv2.BFMatcher(cv2.NORM_L2)
    raw: List[Optional[np.ndarray]] = []
    for f in frames:
        kf, df = sift.detectAndCompute(cv2.cvtColor(f, cv2.COLOR_RGB2GRAY), None)
        m = None
        if df is not None and dr is not None and len(kf) > 10:
            good = [a for a, b in (p for p in bf.knnMatch(dr, df, k=2) if len(p) == 2) if a.distance < 0.75 * b.distance]
            if len(good) >= min_inliers:
                est, inl = cv2.estimateAffinePartial2D(
                    np.float32([kr[g.queryIdx].pt for g in good]), np.float32([kf[g.trainIdx].pt for g in good]),
                    method=cv2.RANSAC, ransacReprojThreshold=3.0)
                if est is not None and inl.sum() >= min_inliers:
                    m = est
        raw.append(m)
    out: List[Optional[np.ndarray]] = list(raw)
    for i, m in enumerate(raw):  # 5-frame moving average inside runs of found frames
        if m is not None:
            near = [raw[j] for j in range(max(0, i - 2), min(len(raw), i + 3)) if raw[j] is not None
                    and np.abs(raw[j][:, 2] - m[:, 2]).max() < 25]  # a jump this big is a cut: don't average across it
            out[i] = np.mean(near, axis=0)
    return out


def composite_object(
    frames: List[np.ndarray],
    obj_rgba: Union[Image.Image, Sequence[Image.Image]],
    base_xy: Tuple[float, float],
    height_px: float,
    transforms: Sequence[Optional[np.ndarray]],
) -> List[np.ndarray]:
    """Stand `obj_rgba` (trimmed to its alpha; one image, or one per frame) with its bottom-centre on `base_xy`
    (reference coords). Frames whose transform is None are left unchanged."""
    objs = obj_rgba if isinstance(obj_rgba, (list, tuple)) else [obj_rgba] * len(frames)
    h0, w0 = frames[0].shape[:2]
    # Sun tint: pull the product's white point toward the shot's average colour (gently).
    mean = frames[0].reshape(-1, 3).mean(0)
    tint = (mean / mean.mean()) ** 0.35
    lum0 = None
    rng = np.random.default_rng(0)
    out = []
    for f, m, obj in zip(frames, transforms, objs):
        if m is None:
            out.append(f)
            continue
        obj = obj.crop(obj.split()[3].getbbox())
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
