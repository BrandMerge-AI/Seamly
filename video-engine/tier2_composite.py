"""Tier 2: localized crop -> VACE inpaint -> feathered composite back onto untouched 4K frames."""
import base64
import os
from pathlib import Path

import cv2
import numpy as np
import requests

from shared.schemas import VACE_FPS, VACE_FRAMES, VACE_H, VACE_W, BBox, InpaintResponse
from slicer import FFMPEG, frame_writer, probe, read_frames, run

AI_SERVER = os.environ.get("AI_SERVER_URL", "http://localhost:8001")
FEATHER_PX = 12
_LOSSLESSISH = ["-c:v", "libx264", "-preset", "fast", "-crf", "10", "-pix_fmt", "yuv420p"]


def _even(v: float) -> int:
    return int(v) // 2 * 2


def plan_crop(bbox: BBox, proxy_wh: tuple[int, int], frame_wh: tuple[int, int]):
    """Map a proxy bbox to native pixels and grow it to a padded crop with VACE's aspect ratio.

    Returns (bbox_native, crop) as (x, y, w, h) tuples in native pixels.
    """
    W, H = frame_wh
    sx, sy = W / proxy_wh[0], H / proxy_wh[1]
    bx, by = max(bbox.x * sx, 0), max(bbox.y * sy, 0)
    bw, bh = min((bbox.x + bbox.w) * sx, W) - bx, min((bbox.y + bbox.h) * sy, H) - by
    if bw <= 0 or bh <= 0:
        raise ValueError(f"bbox {bbox} is outside the {proxy_wh} proxy frame")
    pad = max(FEATHER_PX * 4, 0.25 * max(bw, bh))  # context for VACE + room for the feather
    w, h = bw + 2 * pad, bh + 2 * pad
    ratio = VACE_W / VACE_H
    w, h = (h * ratio, h) if w / h < ratio else (w, w / ratio)
    w, h = min(w, W), min(h, H)  # huge bbox: clamp (aspect may then differ slightly)
    cx = min(max(bx + bw / 2 - w / 2, 0), W - w)
    cy = min(max(by + bh / 2 - h / 2, 0), H - h)
    crop = (_even(cx), _even(cy), _even(w), _even(h))
    return (round(bx), round(by), round(bw), round(bh)), crop


def interpolate_fps(src: str, out: str, size: tuple[int, int], fps, n_frames: int, color: list[str]):
    """16fps VACE patch -> native crop size and FPS, plus film grain.

    shortcut: frame duplication via ffmpeg `fps`; swap in RIFE here when motion judder shows.
    """
    run([FFMPEG, "-y", "-v", "error", "-i", src, "-vf",
         f"scale={size[0]}:{size[1]}:flags=lanczos,fps={fps},noise=alls=3:allf=t,"
         "tpad=stop_mode=clone:stop=-1", "-frames:v", str(n_frames), *_LOSSLESSISH, *color, out])


def run_tier2(slice_path: str, bbox: BBox, proxy_wh: tuple[int, int], prompt: str,
              product_png: str, out: str, workdir: str) -> str:
    """slice_path: native-res slice (from slicer.extract_slice). bbox: in proxy coords.

    shortcut: the bbox/mask is static for the whole slice; feed per-frame boxes from
    Grounded-SAM 2 tracking once that exists.
    """
    wd = Path(workdir); wd.mkdir(parents=True, exist_ok=True)
    info = probe(slice_path)
    n = info["nb_frames"]
    if n / info["fps"] > VACE_FRAMES / VACE_FPS:
        raise ValueError(f"slice is {n / info['fps']:.2f}s; VACE takes at most {VACE_FRAMES / VACE_FPS:.2f}s")
    (bx, by, bw, bh), (cx, cy, cw, ch) = plan_crop(bbox, proxy_wh, (info["width"], info["height"]))
    color = [a for k, f in (("color_space", "-colorspace"), ("color_range", "-color_range"))
             if info[k] and info[k] != "unknown" for a in (f, info[k])]

    # 1. crop -> 832x480 @16fps, exactly 81 frames (last frame cloned if the slice is short)
    crop_mp4 = str(wd / "vace_in.mp4")
    run([FFMPEG, "-y", "-v", "error", "-i", slice_path, "-vf",
         f"crop={cw}:{ch}:{cx}:{cy},scale={VACE_W}:{VACE_H}:flags=lanczos,fps={VACE_FPS},"
         "tpad=stop_mode=clone:stop=-1", "-frames:v", str(VACE_FRAMES), *_LOSSLESSISH, *color, crop_mp4])

    # 2. binary mask video in VACE coordinates
    k = VACE_W / cw
    mask = np.zeros((VACE_H, VACE_W), np.uint8)
    mask[round((by - cy) * k):round((by - cy + bh) * k), round((bx - cx) * k):round((bx - cx + bw) * k)] = 255
    mask_png, mask_mp4 = str(wd / "mask.png"), str(wd / "vace_mask.mp4")
    cv2.imwrite(mask_png, mask)
    run([FFMPEG, "-y", "-v", "error", "-framerate", str(VACE_FPS), "-loop", "1", "-i", mask_png,
         "-frames:v", str(VACE_FRAMES), *_LOSSLESSISH, mask_mp4])

    # 3. inpaint
    with open(crop_mp4, "rb") as v, open(mask_mp4, "rb") as m, open(product_png, "rb") as p:
        r = requests.post(f"{AI_SERVER}/inpaint", data={"prompt": prompt}, timeout=600,
                          files={"video": v, "mask": m, "product": p})
    if not r.ok:
        raise RuntimeError(f"/inpaint {r.status_code}: {r.text[:500]}")
    resp = InpaintResponse.model_validate(r.json())
    if (resp.width, resp.height, resp.fps, resp.num_frames) != (VACE_W, VACE_H, VACE_FPS, VACE_FRAMES):
        raise RuntimeError(f"/inpaint returned wrong format: {resp.width}x{resp.height}@{resp.fps} x{resp.num_frames}")
    patch_vace = wd / "vace_out.mp4"
    patch_vace.write_bytes(base64.b64decode(resp.video_b64))

    # 4. back to native crop size + FPS (+grain)
    patch_native = str(wd / "patch_native.mp4")
    interpolate_fps(str(patch_vace), patch_native, (cw, ch), info["fps"], n, color)

    # 5. feathered composite onto untouched native frames
    alpha = np.zeros((ch, cw), np.float32)
    alpha[by - cy:by - cy + bh, bx - cx:bx - cx + bw] = 1
    alpha = cv2.GaussianBlur(alpha, (0, 0), FEATHER_PX / 2)[..., None]  # ~12px ramp each side
    written = 0
    with frame_writer(out, info) as write:
        for f, p in zip(read_frames(slice_path, info), read_frames(patch_native, {**info, "width": cw, "height": ch})):
            f = f.copy()
            roi = f[cy:cy + ch, cx:cx + cw].astype(np.float32)
            f[cy:cy + ch, cx:cx + cw] = (p * alpha + roi * (1 - alpha) + 0.5).astype(np.uint8)
            write(f)
            written += 1
    if written != n:
        raise RuntimeError(f"composited {written} frames, expected {n}")
    return out
