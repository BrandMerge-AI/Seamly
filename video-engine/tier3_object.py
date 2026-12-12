"""Tier 3: tracked real-label surface product placement (exact brand typography, contact shadow,
scene exposure/white-point/motion-blur matching, optional 3D cylindrical lathe, and person/depth occlusion).

Addresses D6 (docs/PIPELINE.md): Wan 2.1 VACE 1.3B is ideal for generative storefronts, atmospheric props,
and unlabelled objects, whereas real branded cans/bottles/packages need pixel-exact label fidelity.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from PIL import Image

import dispatcher
from shared.schemas import BBox
from slicer import frame_writer, probe, read_frames

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from raul_gateway_8gb.object_compositor import (  # noqa: E402
    bridge_gaps,
    composite_object,
    homography_to_similarity,
    track_anchor,
    track_similarity,
)
from tools.lathe_turntable import LatheProduct  # noqa: E402

CUT_THRESHOLD = 38.0


def _shots_rgb(frames: list[np.ndarray]) -> list[tuple[int, int]]:
    """Detect [start, end) contiguous shots without importing torch."""
    if not frames:
        return []
    small = [cv2.resize(f, (36, 64), interpolation=cv2.INTER_AREA).astype(np.float32) for f in frames]
    cuts = [i for i in range(1, len(small)) if np.median(np.abs(small[i] - small[i - 1]).max(2)) > CUT_THRESHOLD]
    edges = [0, *cuts, len(frames)]
    return list(zip(edges[:-1], edges[1:]))


def _surface_depth(depth: np.ndarray, person: np.ndarray | None, base_xy: tuple[float, float],
                   radius_px: int) -> float | None:
    h, w = depth.shape
    x, y = int(round(base_xy[0])), int(round(base_xy[1]))
    if not (0 <= x < w and 0 <= y < h):
        return None
    x0, x1 = max(0, x - radius_px), min(w, x + radius_px)
    r = max(4, radius_px // 2)
    strip = depth[max(0, y - 3):y + 3, max(0, x - r):x + r].astype(np.float32)
    pstrip = None if person is None else person[max(0, y - 3):y + 3, max(0, x - r):x + r] > 0.5
    sample = strip.ravel() if pstrip is None else strip[~pstrip]
    if sample.size < 8:
        strip = depth[max(0, y - 3):y + 3, x0:x1].astype(np.float32)
        sample = strip.ravel() if person is None else strip[~(person[max(0, y - 3):y + 3, x0:x1] > 0.5)]
    return float(np.percentile(sample, 30)) if sample.size >= 8 else None


def _occluder_mask(depth: np.ndarray, person: np.ndarray | None, base_xy: tuple[float, float],
                   radius_px: int, surface: float | None = None,
                   margin: float = 0.12, feather_px: int = 3) -> np.ndarray:
    h, w = depth.shape
    out = np.zeros((h, w), np.float32) if person is None else person.astype(np.float32).copy()
    x, y = int(round(base_xy[0])), int(round(base_xy[1]))
    x0, x1, y0, y1 = max(0, x - radius_px), min(w, x + radius_px), max(0, y - radius_px), min(h, y + 3)
    if x0 >= x1 or y0 >= y1:
        return out
    d = depth[y0:y1, x0:x1].astype(np.float32)
    p = None if person is None else person[y0:y1, x0:x1] > 0.5
    if surface is None:
        surface = _surface_depth(depth, person, base_xy, radius_px)
    if surface is None:
        return out
    thr = surface * (1 + margin) + 0.02
    occ = np.clip((d - thr) / 0.03, 0, 1)
    if feather_px:
        occ = cv2.GaussianBlur(occ, (0, 0), feather_px)
    if p is not None:
        near = cv2.dilate(p.astype(np.uint8), np.ones((2 * feather_px + 9,) * 2, np.uint8)) > 0
        occ[near] = 0
    out[y0:y1, x0:x1] = np.maximum(out[y0:y1, x0:x1], occ)
    return out


def _compute_occluders(
    bases: list[tuple[float, float] | None],
    sizes: list[float],
    person: list[np.ndarray],
    depth: list[np.ndarray],
    cuts: list[int],
) -> list[np.ndarray | None]:
    out: list[np.ndarray | None] = [None] * len(bases)
    for a, b in zip(cuts, cuts[1:]):
        remembered = None
        for i in range(a, b):
            if bases[i] is None:
                continue
            r = int(sizes[i] * 1.3) + 6
            cur = _surface_depth(depth[i], person[i], bases[i], r)
            if cur is not None and (remembered is None or cur <= remembered * 1.25 + 0.05):
                remembered = cur
            out[i] = _occluder_mask(depth[i], person[i].astype(np.float32), bases[i], r,
                                    surface=remembered).astype(np.float16)
    return out


def _prepare_product_rgba(product_png: str) -> Image.Image:
    """Load product PNG as RGBA; if an opaque studio photo is supplied, cleanly strip uniform studio backdrop."""
    im = Image.open(product_png).convert("RGBA")
    arr = np.asarray(im).copy()
    alpha = arr[..., 3]
    if int(alpha.min()) < 250 and bool((alpha > 16).any()):
        return im

    rgb = arr[..., :3].astype(np.float32)
    ph, pw = rgb.shape[:2]
    c = max(4, min(12, ph // 10, pw // 10))
    corners = np.concatenate([
        rgb[:c, :c].reshape(-1, 3),
        rgb[:c, -c:].reshape(-1, 3),
        rgb[-c:, :c].reshape(-1, 3),
        rgb[-c:, -c:].reshape(-1, 3),
    ], axis=0)
    bg_color = np.median(corners, axis=0)
    bg_std = float(np.std(corners))
    if bg_std < 24.0:
        dist = np.linalg.norm(rgb - bg_color, axis=2)
        soft_a = np.clip((dist - 18.0) / 28.0, 0.0, 1.0)
        if ph >= 40 and pw >= 40:
            gc_mask = np.where(soft_a > 0.65, cv2.GC_PR_FGD, cv2.GC_PR_BGD).astype(np.uint8)
            gc_mask[:c, :] = cv2.GC_BGD
            gc_mask[-c:, :] = cv2.GC_BGD
            gc_mask[:, :c] = cv2.GC_BGD
            gc_mask[:, -c:] = cv2.GC_BGD
            try:
                bgr = cv2.cvtColor(arr[..., :3], cv2.COLOR_RGB2BGR)
                cv2.grabCut(bgr, gc_mask, None, np.zeros((1, 65)), np.zeros((1, 65)), 5, cv2.GC_INIT_WITH_MASK)
                fg = np.isin(gc_mask, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.float32)
                fg = cv2.GaussianBlur(fg, (0, 0), 1.0)
                soft_a = np.maximum(soft_a * fg, fg * 0.95)
            except cv2.error:
                pass
        if float((soft_a > 0.2).mean()) > 0.03:
            arr[..., 3] = np.clip(soft_a * 255.0, 0, 255).astype(np.uint8)
            return Image.fromarray(arr, "RGBA")
    return im


def _fallback_bidirectional_similarity(
    frames: list[np.ndarray], key_idx: int, take_a: int, take_b: int, box: tuple[int, int, int, int]
) -> dict[int, np.ndarray]:
    """Track smooth/low-texture surfaces outward from `key_idx` within `[take_a, take_b)`."""
    res: dict[int, np.ndarray] = {key_idx: np.eye(3, dtype=np.float64)}
    if key_idx < take_b - 1:
        fwd = track_similarity(frames[key_idx:take_b], box)
        for offset, m23 in enumerate(fwd):
            res[key_idx + offset] = np.vstack([m23, [0.0, 0.0, 1.0]])
    if key_idx > take_a:
        bwd = track_similarity(frames[take_a:key_idx + 1][::-1], box)
        for offset, m23 in enumerate(bwd[1:], start=1):
            res[key_idx - offset] = np.vstack([m23, [0.0, 0.0, 1.0]])
    return res


def _scale_similarity_to_native(m23: np.ndarray, sx: float, sy: float) -> np.ndarray:
    out = m23.astype(np.float64).copy()
    out[0, 1] *= sx / sy
    out[1, 0] *= sy / sx
    out[0, 2] *= sx
    out[1, 2] *= sy
    return out


async def render_tier3(
    slice_path: str,
    proxy_slice_path: str,
    bbox: BBox | None,
    product_png: str,
    out: str,
    workdir: str,
    surface_placement: dict | None = None,
    slice_start_sec: float = 0.0,
    use_lathe: bool = False,
) -> tuple[str, str]:
    """Track surface on 720p proxy slice (+ GPU person/depth occlusion when available), then stream-composite
    the exact branded product onto native 1080p/4K frames."""
    wd = Path(workdir)
    wd.mkdir(parents=True, exist_ok=True)
    info = await asyncio.to_thread(probe, slice_path)
    pinfo = await asyncio.to_thread(probe, proxy_slice_path)

    person: list[np.ndarray] | None = None
    depth: list[np.ndarray] | None = None
    occ_tag = "no_occ"
    if dispatcher.USE_REAL_WORKERS:
        try:
            person, depth = await dispatcher.compute_person_and_depth(proxy_slice_path, wd)
            occ_tag = "rvm_dav2_occ"
        except Exception as e:
            print(f"[tier3_object] GPU occlusion unavailable, continuing with planar surface composite: {e}")
            person, depth = None, None

    await asyncio.to_thread(
        _run_tier3_sync,
        slice_path,
        proxy_slice_path,
        info,
        pinfo,
        bbox,
        product_png,
        out,
        surface_placement,
        slice_start_sec,
        use_lathe,
        person,
        depth,
    )
    mode = "lathe3d" if use_lathe else "sprite2d"
    return out, f"local_tier3_object ({mode}+{occ_tag})"


def _run_tier3_sync(
    slice_path: str,
    proxy_slice_path: str,
    info: dict,
    pinfo: dict,
    bbox: BBox | None,
    product_png: str,
    out: str,
    surface_placement: dict | None,
    slice_start_sec: float,
    use_lathe: bool,
    person: list[np.ndarray] | None,
    depth: list[np.ndarray] | None,
) -> str:
    pw, ph = pinfo["width"], pinfo["height"]
    W, H = info["width"], info["height"]
    fps = float(info["fps"])

    proxy_frames = [cv2.cvtColor(f, cv2.COLOR_BGR2RGB) for f in read_frames(proxy_slice_path, pinfo)]
    n = len(proxy_frames)
    if n != info["nb_frames"]:
        raise RuntimeError(f"proxy slice has {n} frames, native has {info['nb_frames']}")

    # Resolve keyframe, base_xy, and height_px in 720p proxy pixels
    if surface_placement and surface_placement.get("base_xy") and surface_placement.get("height_px"):
        bx = float(surface_placement["base_xy"][0])
        by = float(surface_placement["base_xy"][1])
        height_px = float(surface_placement["height_px"])
        rel_t = float(surface_placement.get("key_frame_time_sec", slice_start_sec)) - slice_start_sec
        key_idx = min(max(int(round(rel_t * fps)), 0), n - 1)
    elif bbox is not None:
        bx = bbox.x + bbox.w / 2.0
        by = float(bbox.y + bbox.h)
        height_px = float(max(24, bbox.h))
        key_idx = 0
    else:
        raise ValueError("tier3_object requires either a bbox or AI surface_placement")

    bx = float(np.clip(bx, 16.0, pw - 16.0))
    by = float(np.clip(by, 24.0, ph - 4.0))
    height_px = float(np.clip(height_px, 20.0, ph * 0.85))

    spans = _shots_rgb(proxy_frames)
    cuts = [a for a, _ in spans] + [spans[-1][1]]

    pad_x = max(75, int(round(height_px * 0.8)))
    pad_top = max(38, int(round(height_px * 0.38)))
    pad_bot = max(48, int(round(height_px * 0.48)))
    patch_box = (
        max(0, int(round(bx - pad_x))),
        max(0, int(round(by - pad_top))),
        min(pw, int(round(bx + pad_x))),
        min(ph, int(round(by + pad_bot))),
    )

    hs = track_anchor(proxy_frames, key_idx, patch_box, person)
    hs = bridge_gaps(proxy_frames, hs, cuts, person)

    # Smooth/low-texture surface fallback inside the keyframe's shot so tripod desk shots never drop out
    take_a, take_b = next(((a, b) for a, b in spans if a <= key_idx < b), (0, n))
    found_in_take = sum(hs[i] is not None for i in range(take_a, take_b))
    if found_in_take < max(2, int(0.35 * (take_b - take_a))):
        wide_box = (
            max(0, int(round(bx - max(180, pad_x * 2)))),
            max(0, int(round(by - max(140, pad_top * 3)))),
            min(pw, int(round(bx + max(180, pad_x * 2)))),
            min(ph, int(round(by + max(120, pad_bot * 2)))),
        )
        fb = _fallback_bidirectional_similarity(proxy_frames, key_idx, take_a, take_b, wide_box)
        for idx_f, hm_f in fb.items():
            if hs[idx_f] is None:
                hs[idx_f] = hm_f

    sims_proxy: list[Optional[np.ndarray]] = [
        None if h is None else homography_to_similarity(h, (bx, by)) for h in hs
    ]
    bases_proxy = [
        None if h is None else tuple(cv2.perspectiveTransform(np.float32([[[bx, by]]]), h)[0, 0])
        for h in hs
    ]
    sizes_proxy = [
        0.0 if sim is None else height_px * float(np.hypot(sim[0, 0], sim[1, 0]))
        for sim in sims_proxy
    ]

    occluders_proxy: list[np.ndarray | None] | None = None
    if person is not None and depth is not None and len(person) == n and len(depth) == n:
        occluders_proxy = _compute_occluders(bases_proxy, sizes_proxy, person, depth, cuts)

    del proxy_frames

    # Build product RGBA sprite(s)
    sprites: Image.Image | list[Image.Image]
    if use_lathe:
        bgr_photo = cv2.imread(product_png, cv2.IMREAD_COLOR)
        if bgr_photo is None:
            raise ValueError(f"Cannot read product image {product_png}")
        try:
            prod = LatheProduct(cv2.cvtColor(bgr_photo, cv2.COLOR_BGR2RGB))
            f_px = 1.07 * pw
            sprites = []
            for b in bases_proxy:
                yaw = 0.0 if b is None else -(np.arctan((b[0] - pw / 2) / f_px) - np.arctan((bx - pw / 2) / f_px))
                sprites.append(
                    Image.fromarray(prod.render(yaw, 0.4).astype(np.uint8), "RGBA")
                    if b is not None else Image.new("RGBA", (4, 4), (0, 0, 0, 0))
                )
        except Exception as e:
            print(f"[tier3_object] LatheProduct fallback to 2D RGBA cutout: {e}")
            sprites = _prepare_product_rgba(product_png)
    else:
        sprites = _prepare_product_rgba(product_png)

    sx, sy = W / float(pw), H / float(ph)
    base_native = (bx * sx, by * sy)
    height_native = height_px * sy
    sims_native = [None if s is None else _scale_similarity_to_native(s, sx, sy) for s in sims_proxy]

    # Stream native frames in bounded batches, anchoring frame 0 + previous frame so tint/lum0/motion-blur stay seamless
    BATCH = 24
    native_iter = read_frames(slice_path, info)
    written = 0
    anchor_rgb: np.ndarray | None = None
    anchor_sim: Optional[np.ndarray] = None
    prev_rgb: np.ndarray | None = None
    prev_sim: Optional[np.ndarray] = None
    anchor_sprite: Image.Image | None = None
    prev_sprite: Image.Image | None = None

    with frame_writer(out, info) as write:
        for start_i in range(0, n, BATCH):
            end_i = min(n, start_i + BATCH)
            batch_rgb = [cv2.cvtColor(next(native_iter), cv2.COLOR_BGR2RGB) for _ in range(end_i - start_i)]
            batch_sims = sims_native[start_i:end_i]
            is_list = isinstance(sprites, list)
            batch_sprites = sprites[start_i:end_i] if is_list else sprites
            batch_occ: list[np.ndarray | None] | None = None
            if occluders_proxy is not None:
                batch_occ = [
                    None if occluders_proxy[j] is None else (
                        occluders_proxy[j].astype(np.float32)
                        if (W, H) == (pw, ph)
                        else cv2.resize(occluders_proxy[j].astype(np.float32), (W, H), interpolation=cv2.INTER_LINEAR)
                    )
                    for j in range(start_i, end_i)
                ]

            if anchor_rgb is None:
                # Pick first active transform frame in batch (or frame 0) as the clip's lighting reference
                ref_k = next((k for k, sm in enumerate(batch_sims) if sm is not None), 0)
                anchor_rgb = batch_rgb[ref_k]
                anchor_sim = batch_sims[ref_k]
                anchor_sprite = batch_sprites[ref_k] if is_list else sprites  # type: ignore[index]

            prefix_n = 0
            in_rgb = batch_rgb
            in_sims = batch_sims
            in_sprites = batch_sprites
            in_occ = batch_occ
            if start_i > 0 and anchor_rgb is not None and prev_rgb is not None:
                prefix_n = 2
                in_rgb = [anchor_rgb, prev_rgb, *batch_rgb]
                in_sims = [anchor_sim, prev_sim, *batch_sims]
                if is_list:
                    assert anchor_sprite is not None and prev_sprite is not None
                    in_sprites = [anchor_sprite, prev_sprite, *batch_sprites]  # type: ignore[misc]
                if batch_occ is not None:
                    in_occ = [None, None, *batch_occ]

            comp_rgb = composite_object(
                in_rgb,
                in_sprites,
                base_native,
                height_native,
                in_sims,
                in_occ,
            )[prefix_n:]

            prev_rgb = batch_rgb[-1]
            prev_sim = batch_sims[-1]
            if is_list:
                prev_sprite = batch_sprites[-1]  # type: ignore[index]

            for fr_rgb in comp_rgb:
                write(cv2.cvtColor(fr_rgb, cv2.COLOR_RGB2BGR))
                written += 1

    if written != n:
        raise RuntimeError(f"tier3_object wrote {written} frames, expected {n}")
    return out
