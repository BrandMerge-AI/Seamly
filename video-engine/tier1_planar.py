"""Tier 1: planar logo/screen insertion. Track the surface on the 720p proxy, warp the brand PNG
onto the native 4K frames. Tracking: CoTracker3 subprocess when USE_REAL_WORKERS=true, else
OpenCV LK + homography on the CPU. Rendering: OpenCV warp + NVENC encode.
"""
import asyncio
from pathlib import Path

import cv2
import numpy as np

import dispatcher
from shared.schemas import BBox
from slicer import frame_writer, probe, read_frames


def track_corners(proxy_frames, bbox: BBox) -> list[np.ndarray]:
    """Per-frame 4 corners (TL, TR, BR, BL; proxy px) of the plane under `bbox` on frame 0.

    Tracks features inside the box with LK optical flow and fits a RANSAC homography to frame 0,
    so corners stay put even when the corners themselves have no texture.
    CPU fallback for CoTracker3 (USE_REAL_WORKERS); LK drifts more on long/fast shots.
    """
    x, y, w, h = bbox.x, bbox.y, bbox.w, bbox.h
    corners0 = np.float32([[x, y], [x + w, y], [x + w, y + h], [x, y + h]])
    frames = iter(proxy_frames)
    prev = cv2.cvtColor(next(frames), cv2.COLOR_BGR2GRAY)
    roi = np.zeros_like(prev); roi[max(y, 0):y + h, max(x, 0):x + w] = 255
    ref = cv2.goodFeaturesToTrack(prev, 300, 0.01, 5, mask=roi)
    cur = ref
    out = [corners0]
    max_step = 0.1 * np.hypot(w, h)  # a real plane can't jump more than this per frame
    for f in frames:
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        quad = out[-1]  # default: hold last good pose (textureless box stays static)
        if ref is not None and len(ref) >= 8:
            nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev, g, cur, None, winSize=(21, 21), maxLevel=3)
            ok = st.ravel() == 1
            ref, cur = ref[ok], nxt[ok]
            if len(cur) >= 8:
                H, inl = cv2.findHomography(ref, cur, cv2.RANSAC, 3.0)
                if H is not None and inl.mean() >= 0.5:
                    q = cv2.perspectiveTransform(corners0[None], H)[0]
                    if _plausible(out[-1], q, max_step):  # rejects fits to a moving object/aperture slide
                        quad = q
        out.append(quad)
        prev = g
    return out


def stabilize(corners: list[np.ndarray], bbox: BBox) -> list[np.ndarray]:
    """Hold the last good pose wherever an external tracker's quad jumps, flips or balloons."""
    max_step, out = 0.1 * np.hypot(bbox.w, bbox.h), [corners[0]]
    for q in corners[1:]:
        out.append(q if _plausible(out[-1], np.float32(q), max_step) else out[-1])
    return out


def _plausible(prev: np.ndarray, q: np.ndarray, max_step: float) -> bool:
    area = cv2.contourArea(q)
    return (cv2.isContourConvex(q) and 0.8 < area / max(cv2.contourArea(prev), 1e-6) < 1.25
            and float(np.abs(q - prev).max()) < max_step)


def _fit_rgba(png_path: str, aspect: float) -> np.ndarray:
    """Load as BGRA and pad with transparency to `aspect` (w/h) so the logo isn't stretched."""
    img = cv2.imread(png_path, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError(f"cannot read image {png_path}")
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
    elif img.shape[2] == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
    h, w = img.shape[:2]
    pw, ph = max(int(h * aspect) - w, 0), max(int(w / aspect) - h, 0)
    return cv2.copyMakeBorder(img, ph // 2, ph - ph // 2, pw // 2, pw - pw // 2, cv2.BORDER_CONSTANT, value=0)


async def render_tier1(slice_path: str, proxy_slice_path: str, bbox: BBox, product_png: str, out: str,
                       workdir: str) -> str:
    corners = None
    if dispatcher.USE_REAL_WORKERS:
        corners = stabilize(await dispatcher.track_cotracker(proxy_slice_path, bbox, Path(workdir) / "corners.json"),
                            bbox)
    return await asyncio.to_thread(run_tier1, slice_path, proxy_slice_path, bbox, product_png, out, corners)


def run_tier1(slice_path: str, proxy_slice_path: str, bbox: BBox, product_png: str, out: str,
              corners: list[np.ndarray] | None = None) -> str:
    """slice_path / proxy_slice_path: the same frame range cut from the native video and its proxy.
    corners: per-frame proxy-px corners (e.g. from CoTracker3); tracked with OpenCV if None.
    """
    info, pinfo = probe(slice_path), probe(proxy_slice_path)
    if corners is None:
        corners = track_corners(read_frames(proxy_slice_path, pinfo), bbox)
    if len(corners) != info["nb_frames"]:
        raise RuntimeError(f"proxy slice has {len(corners)} frames, native has {info['nb_frames']}")
    W, H = info["width"], info["height"]
    scale = np.float32([W / pinfo["width"], H / pinfo["height"]])
    logo = _fit_rgba(product_png, bbox.w / bbox.h)
    lh, lw = logo.shape[:2]
    src_quad = np.float32([[0, 0], [lw, 0], [lw, lh], [0, lh]])

    with frame_writer(out, info) as write:
        for f, c in zip(read_frames(slice_path, info), corners):
            c = c * scale
            x0, y0 = np.maximum(np.floor(c.min(0)).astype(int), 0)
            x1, y1 = np.minimum(np.ceil(c.max(0)).astype(int), [W, H])
            if x1 > x0 and y1 > y0:  # only warp/blend the quad's bounding box, not the full 4K frame
                M = cv2.getPerspectiveTransform(src_quad, (c - [x0, y0]).astype(np.float32))
                warped = cv2.warpPerspective(logo, M, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR)
                a = warped[..., 3:4].astype(np.float32) / 255
                f = f.copy()
                roi = f[y0:y1, x0:x1].astype(np.float32)
                f[y0:y1, x0:x1] = (warped[..., :3] * a + roi * (1 - a) + 0.5).astype(np.uint8)
            write(f)
    return out
