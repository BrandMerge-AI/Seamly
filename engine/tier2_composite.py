"""Tier 2: localized crop -> VACE inpaint -> feathered composite back onto untouched 4K frames.

USE_REAL_WORKERS=true: SAM 2 per-frame masks (VACE mask + composite alpha follow the object),
Real-ESRGAN x2 on the patch when the crop is much larger than 832x480, RIFE back to source FPS.
Otherwise: static bbox mask and ffmpeg frame duplication (fast, no GPU models).
run_tier2_range splits an edit of any length into consecutive VACE_FRAMES-long /v1/vace/inpaint calls.
"""
import asyncio
import math
import shutil
from pathlib import Path

import cv2
import numpy as np

import dispatcher
from ai_client import vace_inpaint
from proxy import make_proxy
from shared.schemas import VACE_FPS, VACE_FRAMES, VACE_H, VACE_W, BBox
from slicer import FFMPEG, _matrix, extract_slice, frame_range, frame_writer, probe, read_frames, run

FEATHER_PX = 12
ESRGAN_ABOVE = 1.5  # upscale the patch with Real-ESRGAN when the crop is >1.5x the VACE size
_LOSSLESSISH = ["-c:v", "libx264", "-preset", "fast", "-crf", "10", "-pix_fmt", "yuv420p"]
GRAIN = "noise=alls=3:allf=t"


def _even(v: float) -> int:
    return int(v) // 2 * 2


def _chunk_vace_frames(n_native: int, fps: float) -> int:
    """Smallest 4k+1 VACE frame count (>= min(81, VACE_FRAMES)) covering `n_native` source frames.
    81 frames (~5.06s @16fps) is one full color-stable Wan 2.1 VACE 1.3B window; short <=5s edits
    pad only to 81 instead of 241, avoiding 3 redundant diffusion windows on cloned frames."""
    raw = max(2, math.ceil(n_native * VACE_FPS / float(fps)))
    floor_f = min(81, VACE_FRAMES)
    aligned = max(floor_f, ((raw - 1 + 3) // 4) * 4 + 1)
    return min(VACE_FRAMES, aligned)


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
    """Fallback: 16fps VACE patch -> native crop size and FPS by frame duplication, plus grain."""
    run([FFMPEG, "-y", "-v", "error", "-i", src, "-vf",
         f"scale={size[0]}:{size[1]}:flags=lanczos,fps={fps},{GRAIN},"
         "tpad=stop_mode=clone:stop=-1", "-frames:v", str(n_frames), *_LOSSLESSISH, *color, out])


def _read_masks(mask_mp4: str) -> list[np.ndarray]:
    cap = cv2.VideoCapture(mask_mp4)
    masks = []
    while (ok := cap.read())[0]:
        masks.append(ok[1][..., 0] > 127)
    cap.release()
    return masks


_CLOSE_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))


def _fill_holes(mask: np.ndarray) -> np.ndarray:
    """Close small gaps and fill internal holes so object masks never have Swiss-cheese cutouts."""
    m8 = cv2.morphologyEx((mask.astype(np.uint8) * 255), cv2.MORPH_CLOSE, _CLOSE_KERNEL)
    contours, _ = cv2.findContours(m8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros_like(m8)
    cv2.drawContours(filled, contours, -1, 255, cv2.FILLED)
    return filled > 127


def _prepare_masks(masks: list[np.ndarray], bbox: BBox | None, require_sam: bool = False) -> list[np.ndarray] | None:
    """Clean per-frame SAM 2 masks, propagate across brief dropouts, and fall back to a static
    box mask when SAM 2 fails to track (e.g. placing a product onto an empty surface)."""
    cleaned = [_fill_holes(m) if m.any() else m for m in masks]
    have = [i for i, m in enumerate(cleaned) if m.any()]
    if not have:
        print("SAM 2 found no object in the box; using the static bbox mask")
        return None
    if not require_sam:
        track_ratio = len(have) / len(cleaned)
        med_area = float(np.median([int(cleaned[i].sum()) for i in have]))
        box_area = max(1, bbox.w * bbox.h) if bbox else 1
        leak_ratio = 0.0
        if bbox is not None:
            m0 = cleaned[have[0]]
            H, W = m0.shape[:2]
            px, py = round(0.25 * bbox.w), round(0.25 * bbox.h)
            inside = np.zeros_like(m0)
            inside[max(0, bbox.y - py):min(H, bbox.y + bbox.h + py),
                   max(0, bbox.x - px):min(W, bbox.x + bbox.w + px)] = True
            leak_ratio = float((m0 & ~inside).sum()) / max(1, int(m0.sum()))
        if (track_ratio < 0.2
                or (bbox and (med_area < 0.02 * box_area or med_area > 2.0 * box_area or leak_ratio > 0.35))):
            print(f"SAM 2 mask unsuitable for box (tracked {len(have)}/{len(cleaned)}, "
                  f"area {med_area / box_area:.2f}x box, leak {leak_ratio:.2f}); using static bbox mask")
            return None
    last = cleaned[have[0]]
    out = []
    for m in cleaned:
        last = m if m.any() else last
        out.append(last)
    return out


def _crop_mask(mask: np.ndarray, crop_proxy: tuple[float, float, float, float], size: tuple[int, int]) -> np.ndarray:
    """Cut the crop region out of a proxy-res mask and resize it to `size` (float32 0..1)."""
    x, y, w, h = crop_proxy
    M = np.float32([[size[0] / w, 0, -x * size[0] / w], [0, size[1] / h, -y * size[1] / h]])  # sub-pixel exact
    return cv2.warpAffine(mask.astype(np.float32), M, size, flags=cv2.INTER_LINEAR)


async def run_tier2_range(src: str, proxy: str, start_sec: float, end_sec: float, bbox: BBox | None,
                          prompt: str, product_png: str, workdir: str, mask_mode: str = "auto",
                          job_id: str = "0", negative_prompt: str = "") -> tuple[list[str], str]:
    """Tier 2 over [start_sec, end_sec) of any length: near-equal consecutive chunks that each fit one
    /v1/vace/inpaint call, rendered in order. The object box tracked at the end of a chunk seeds the next one,
    and its last generated frame is the next chunk's anchor (when the crop stays the same).
    Returns (edited native slices in order, for slicer.splice; heavy node driver_used).
    """
    info, pinfo = await asyncio.to_thread(probe, src), await asyncio.to_thread(probe, proxy)
    s, e = frame_range(info, start_sec, end_sec)
    per = max(1, math.floor((VACE_FRAMES - 1) * float(info["fps"]) / VACE_FPS))  # native frames per call
    k = math.ceil((e - s) / per)
    cuts = [s + round(i * (e - s) / k) for i in range(k + 1)]
    parts, anchor, drivers = [], None, set()
    for i, (a, b) in enumerate(zip(cuts, cuts[1:])):
        wd = Path(workdir) / f"chunk{i:03d}"; wd.mkdir(parents=True, exist_ok=True)
        t0, t1 = a / info["fps"], b / info["fps"]  # Fractions: frame_range maps them back to exactly a, b
        native = await asyncio.to_thread(extract_slice, src, t0, t1, str(wd / "slice.mp4"))
        proxy_slice = await asyncio.to_thread(extract_slice, proxy, t0, t1, str(wd / "proxy_slice.mp4"))
        print(f"tier2 chunk {i + 1}/{k}: frames {a}-{b}")
        out, bbox, anchor, driver = await run_tier2(
            native, bbox, (pinfo["width"], pinfo["height"]), prompt, product_png, str(wd / "edited.mp4"), str(wd),
            proxy_slice=proxy_slice, mask_mode=mask_mode, job_id=job_id, chunk_id=f"c{i:03d}", anchor=anchor,
            negative_prompt=negative_prompt)
        parts.append(out)
        drivers.add(driver)
    return parts, ", ".join(sorted(drivers))


async def run_tier2(slice_path: str, bbox: BBox | None, proxy_wh: tuple[int, int], prompt: str,
                    product_png: str, out: str, workdir: str, proxy_slice: str | None = None,
                    mask_mode: str = "auto", job_id: str = "0", chunk_id: str = "c000",
                    anchor: tuple[tuple, str] | None = None,
                    negative_prompt: str = "") -> tuple[str, BBox, tuple[tuple, str], str]:
    """slice_path: native-res slice of at most one /v1/vace/inpaint call (VACE_FRAMES @16fps).
    bbox: in proxy coords (or None for DINO). proxy_slice: the same frames cut from the 720p proxy
    (auto-generated if omitted when USE_REAL_WORKERS). mask_mode: 'auto' | 'sam2' | 'dino' | 'box'.
    anchor: (crop, png) from the previous chunk; sent only if this chunk's crop is the same (§4.2).
    Returns (out, box of the object on the slice's last frame in proxy coords, anchor for the next chunk,
    heavy node driver_used).
    """
    wd = Path(workdir); wd.mkdir(parents=True, exist_ok=True)
    info = await asyncio.to_thread(probe, slice_path)
    n = info["nb_frames"]
    # 1-frame rounding slack so requests at <= 81/16s (5.0625s) never fail after frame snapping
    if (n - 1) / info["fps"] > VACE_FRAMES / VACE_FPS + 1e-6:
        raise ValueError(f"slice is {n / info['fps']:.2f}s; VACE takes at most {VACE_FRAMES / VACE_FPS:.2f}s")

    masks, last_box = None, None  # masks None = static bbox
    if dispatcher.USE_REAL_WORKERS and mask_mode != "box":
        if not proxy_slice:
            proxy_slice = str(wd / "auto_proxy_slice.mp4")
            await asyncio.to_thread(make_proxy, slice_path, proxy_slice, proxy_wh[1])
            p_auto = await asyncio.to_thread(probe, proxy_slice)
            proxy_wh = (p_auto["width"], p_auto["height"])

        use_dino = (mask_mode == "dino") or (bbox is None)
        sam = None
        if use_dino:
            try:
                mask_mp4, sam = await dispatcher.segment_sam2(proxy_slice, wd, prompt=prompt)
            except RuntimeError as e:
                if bbox is None:
                    raise ValueError(f"GroundingDINO could not detect '{prompt}' in the clip; "
                                     "specify bbox_x/y/w/h or refine the prompt") from e
                print(f"GroundingDINO missed '{prompt}', falling back to bbox with SAM 2")
                mask_mp4, sam = await dispatcher.segment_sam2(proxy_slice, wd, box=bbox)
        else:
            mask_mp4, sam = await dispatcher.segment_sam2(proxy_slice, wd, box=bbox)

        raw_masks = await asyncio.to_thread(_read_masks, mask_mp4)
        if len(raw_masks) != n:
            raise RuntimeError(f"SAM 2 returned {len(raw_masks)} masks for {n} frames")
        require_sam = (mask_mode in ("sam2", "dino")) or (bbox is None)
        masks = _prepare_masks(raw_masks, bbox, require_sam=require_sam)
        if masks is not None and (boxes := [b for b in sam["boxes"] if b]):  # crop holds object on every frame
            last_box = BBox(x=boxes[-1][0], y=boxes[-1][1], w=boxes[-1][2], h=boxes[-1][3])
            x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
            x1, y1 = max(b[0] + b[2] for b in boxes), max(b[1] + b[3] for b in boxes)
            bbox = BBox(x=x0, y=y0, w=max(1, x1 - x0), h=max(1, y1 - y0))

    if bbox is None:
        raise ValueError("bbox is required when USE_REAL_WORKERS=false or mask_mode='box'")

    (bx, by, bw, bh), (cx, cy, cw, ch) = plan_crop(bbox, proxy_wh, (info["width"], info["height"]))
    sx, sy = proxy_wh[0] / info["width"], proxy_wh[1] / info["height"]
    crop_proxy = (cx * sx, cy * sy, cw * sx, ch * sy)
    color = [a for k, f in (("color_space", "-colorspace"), ("color_range", "-color_range"))
             if info[k] and info[k] != "unknown" for a in (f, info[k])]

    crop_mp4, mask_mp4 = str(wd / "vace_in.mp4"), str(wd / "vace_mask.mp4")
    v_frames = _chunk_vace_frames(n, float(info["fps"]))
    await asyncio.to_thread(_make_vace_inputs, slice_path, info, wd, (bx, by, bw, bh), (cx, cy, cw, ch),
                            crop_proxy, masks, color, crop_mp4, mask_mp4, v_frames)
    raw_vace = wd / "vace_out_raw.mp4"  # network wait, no thread needed
    crop = (cx, cy, cw, ch)
    kx, ky = VACE_W / cw, VACE_H / ch
    mask_norm = [(bx - cx) * kx / VACE_W, (by - cy) * ky / VACE_H, (bx + bw - cx) * kx / VACE_W, (by + bh - cy) * ky / VACE_H]
    driver = await vace_inpaint(job_id, chunk_id, crop_mp4, mask_mp4, product_png, prompt, str(raw_vace),
                                negative_prompt=negative_prompt, mask_bbox_norm=mask_norm,
                                anchor_png=anchor[1] if anchor and anchor[0] == crop else None)
    # last *active* 16 fps frame (the input is padded to v_frames by cloning) anchors the next chunk
    last = min(v_frames, math.ceil(n * VACE_FPS / float(info["fps"]))) - 1
    next_anchor = str(wd / "anchor.png")
    await asyncio.to_thread(run, [FFMPEG, "-y", "-v", "error", "-i", str(raw_vace), "-vf",
                                  f"select=eq(n\\,{last})", "-frames:v", "1", next_anchor])
    patch_vace = wd / "vace_out.mp4"
    await asyncio.to_thread(match_colors, crop_mp4, str(raw_vace), wd / "vace_mask", info, str(patch_vace))

    if dispatcher.USE_REAL_WORKERS:
        patch = await _restore_real(str(patch_vace), info, wd, cw, v_frames)
    else:
        patch = str(wd / "patch_native.mp4")
        await asyncio.to_thread(interpolate_fps, str(patch_vace), patch, (cw, ch), info["fps"], n, color)
    await asyncio.to_thread(_composite, slice_path, info, patch, (bx, by, bw, bh), (cx, cy, cw, ch),
                            crop_proxy, masks, out)
    return out, last_box or bbox, (crop, next_anchor), driver


def match_colors(sent_mp4: str, got_mp4: str, mask_dir: Path, info: dict, out_mp4: str) -> np.ndarray:
    """Undo colour drift from the AI worker's decode/encode (matrix, range, tone): fit a centered
    ridge-regularized 3x4 colour transform got->sent on unmasked pixels (shrunk toward identity so
    low-diversity backgrounds like sky/walls never distort novel product colours)."""
    vinfo = {**info, "width": VACE_W, "height": VACE_H}
    sent, got = list(read_frames(sent_mp4, vinfo)), list(read_frames(got_mp4, vinfo))
    if len(got) != len(sent):
        raise RuntimeError(f"/v1/vace/inpaint patch decodes to {len(got)} frames, expected {len(sent)}")
    grow = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25))
    xs, ys = [], []
    for j in range(0, len(got), 4):
        keep = cv2.dilate(cv2.imread(str(mask_dir / f"{j:05d}.png"), cv2.IMREAD_GRAYSCALE), grow)[::4, ::4] == 0
        xs.append(got[j][::4, ::4][keep]); ys.append(sent[j][::4, ::4][keep])
    X, Y = np.concatenate(xs).astype(np.float32), np.concatenate(ys).astype(np.float32)
    if len(X) < 2000:  # mask covers most of the crop: nothing reliable to calibrate against
        M = np.hstack([np.eye(3, dtype=np.float32), np.zeros((3, 1), dtype=np.float32)])
    else:
        mx, my = X.mean(axis=0), Y.mean(axis=0)
        Xc, Yc = X - mx, Y - my
        # Strong ridge prior (std~63^2=4000) fits codec range/matrix drift without overfitting single-hue skies
        reg = float(len(X)) * 4000.0 * np.eye(3, dtype=np.float32)
        dA = np.linalg.solve(Xc.T @ Xc + reg, Xc.T @ (Yc - Xc)).T
        A = np.eye(3, dtype=np.float32) + dA
        np.fill_diagonal(A, np.clip(np.diag(A), 0.94, 1.06))
        off_diag = ~np.eye(3, dtype=bool)
        A[off_diag] = np.clip(A[off_diag], -0.05, 0.05)
        b = np.clip(my - A @ mx, -16.0, 16.0)
        # Keep neutral white (255,255,255) from picking up a colour cast when calibrating on a monochrome scene
        white_out = A @ np.full(3, 255.0, np.float32) + b
        chroma_drift = white_out - white_out.mean()
        b -= np.clip(chroma_drift - np.clip(chroma_drift, -4.0, 4.0), -16.0, 16.0)
        M = np.hstack([A, b[:, None]]).astype(np.float32)
    with frame_writer(out_mp4, {**vinfo, "fps": VACE_FPS}, extra=_LOSSLESSISH) as write:
        for f in got:
            write(np.clip(cv2.transform(f.astype(np.float32), M), 0, 255).astype(np.uint8))
    return M


def _make_vace_inputs(slice_path, info, wd, bbox, crop, crop_proxy, masks, color, crop_mp4, mask_mp4,
                      v_frames: int = VACE_FRAMES):
    (bx, by, bw, bh), (cx, cy, cw, ch) = bbox, crop
    # 1. crop -> 832x480 @16fps, exactly v_frames (4k+1) frames (last frame cloned if the slice is short)
    run([FFMPEG, "-y", "-v", "error", "-i", slice_path, "-vf",
         f"crop={cw}:{ch}:{cx}:{cy},scale={VACE_W}:{VACE_H}:flags=lanczos,fps={VACE_FPS},"
         "tpad=stop_mode=clone:stop=-1", "-frames:v", str(v_frames), *_LOSSLESSISH, *color, crop_mp4])

    # 2. binary mask video in VACE coordinates (separate kx/ky handles clamped aspect ratios)
    mdir = wd / "vace_mask"; mdir.mkdir(exist_ok=True)
    if masks is None:  # static box
        kx, ky = VACE_W / cw, VACE_H / ch
        rect = np.zeros((VACE_H, VACE_W), np.uint8)
        rect[round((by - cy) * ky):round((by - cy + bh) * ky),
             round((bx - cx) * kx):round((bx - cx + bw) * kx)] = 255
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))  # small margin around the object for VACE
    for j in range(v_frames):
        if masks is None:
            m = rect
        else:  # 16fps frame j shows source frame round(j * fps / 16), as ffmpeg's fps filter picks
            src = masks[min(round(j * float(info["fps"]) / VACE_FPS), len(masks) - 1)]
            m = cv2.dilate((_crop_mask(src, crop_proxy, (VACE_W, VACE_H)) > 0.5).astype(np.uint8) * 255, kernel)
        cv2.imwrite(str(mdir / f"{j:05d}.png"), m)
    run([FFMPEG, "-y", "-v", "error", "-framerate", str(VACE_FPS), "-i", str(mdir / "%05d.png"),
         "-frames:v", str(v_frames), *_LOSSLESSISH, mask_mp4])


async def _restore_real(patch_vace: str, info: dict, wd: Path, cw: int, v_frames: int = VACE_FRAMES) -> str:
    """VACE patch -> active PNGs -> (Real-ESRGAN x2) -> RIFE to source FPS. Returns the PNG folder."""
    m, r = _matrix(info)
    # Only extract/upscale/interpolate active VACE frames (skipping cloned padding on short slices)
    v_used = min(v_frames, max(2, math.ceil(info["nb_frames"] * VACE_FPS / float(info["fps"])) + 1))
    raw, esr, rife = wd / "patch_png", wd / "patch_esrgan", wd / "patch_rife"
    for d in (raw, esr, rife):
        shutil.rmtree(d, ignore_errors=True)
    raw.mkdir(exist_ok=True)
    await asyncio.to_thread(run, [FFMPEG, "-y", "-v", "error", "-i", patch_vace, "-vf",
                                  f"scale=in_color_matrix={m}:in_range={r}", "-frames:v", str(v_used),
                                  "-pix_fmt", "rgb24", str(raw / "%08d.png")])
    src = raw
    if cw > VACE_W * ESRGAN_ABOVE:
        await dispatcher.upscale_esrgan(raw, esr)
        src = esr
    # RIFE output i samples input time i * v_used / n_rife; n_rife = v_used * fps / 16 keeps exact speed
    n_rife = max(info["nb_frames"], round(v_used * float(info["fps"]) / VACE_FPS))
    await dispatcher.run_rife(src, rife, n_rife)
    return str(rife)


def _composite(slice_path, info, patch, bbox, crop, crop_proxy, masks, out):
    (bx, by, bw, bh), (cx, cy, cw, ch), n = bbox, crop, info["nb_frames"]
    pinfo = {**info, "width": cw, "height": ch}
    if Path(patch).is_dir():  # RIFE PNGs: scale + grain straight to raw frames, no yuv round trip
        patches = read_frames(str(Path(patch) / "%08d.png"), pinfo,
                              input_args=["-framerate", str(info["fps"]), "-start_number", "1"],
                              vf=f"scale={cw}:{ch}:flags=lanczos,{GRAIN},tpad=stop_mode=clone:stop=-1")
    else:
        patches = read_frames(patch, pinfo)

    if masks is None:
        alpha = np.zeros((ch, cw), np.float32)
        alpha[by - cy:by - cy + bh, bx - cx:bx - cx + bw] = 1
        static = cv2.GaussianBlur(alpha, (0, 0), FEATHER_PX / 2)[..., None]  # ~12px ramp each side
    grow = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (FEATHER_PX + 1, FEATHER_PX + 1))
    written = 0
    with frame_writer(out, info) as write:
        for t, (f, p) in enumerate(zip(read_frames(slice_path, info), patches)):
            if masks is None:
                alpha = static
            else:  # follow the object: grow by half the feather, then ~12px ramp
                a = cv2.dilate((_crop_mask(masks[t], crop_proxy, (cw, ch)) > 0.5).astype(np.float32), grow)
                alpha = cv2.GaussianBlur(a, (0, 0), FEATHER_PX / 2)[..., None]
            f = f.copy()
            roi = f[cy:cy + ch, cx:cx + cw].astype(np.float32)
            f[cy:cy + ch, cx:cx + cw] = (p * alpha + roi * (1 - alpha) + 0.5).astype(np.uint8)
            write(f)
            written += 1
    if written != n:
        raise RuntimeError(f"composited {written} frames, expected {n}")
