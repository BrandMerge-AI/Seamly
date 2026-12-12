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


def homography_to_similarity(hm: np.ndarray, xy: Tuple[float, float]) -> np.ndarray:
    """2x3 similarity that matches homography `hm` at point `xy` (position, local scale, roll)."""
    p = np.float32([[[xy[0], xy[1]], [xy[0] + 1, xy[1]], [xy[0], xy[1] + 1]]])
    q = cv2.perspectiveTransform(p, hm)[0]
    jx, jy = q[1] - q[0], q[2] - q[0]
    s = float(np.sqrt(abs(jx[0] * jy[1] - jx[1] * jy[0])))
    ang = float(np.arctan2(jx[1], jx[0]))
    m = np.array([[s * np.cos(ang), -s * np.sin(ang), 0], [s * np.sin(ang), s * np.cos(ang), 0]])
    m[:, 2] = q[0] - m[:, :2] @ np.array(xy)
    return m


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
    occluders: Optional[Sequence[Optional[np.ndarray]]] = None,
) -> List[np.ndarray]:
    """Stand `obj_rgba` (trimmed to its alpha; one image, or one per frame) with its bottom-centre on `base_xy`
    (reference coords). `transforms`: per frame a 2x3 similarity or a 3x3 homography (reference -> frame), None =
    frame unchanged. `occluders`: per frame HxW in [0,1], 1 = something in front of the product (hides it)."""
    objs = obj_rgba if isinstance(obj_rgba, (list, tuple)) else [obj_rgba] * len(frames)
    h0, w0 = frames[0].shape[:2]
    # Sun tint: pull the product's white point toward the shot's average colour (gently).
    mean = frames[0].reshape(-1, 3).mean(0)
    tint = (mean / mean.mean()) ** 0.35
    lum0 = None
    rng = np.random.default_rng(0)
    out = []
    prev_base = None
    for idx, (f, m, obj) in enumerate(zip(frames, transforms, objs)):
        if m is None:
            out.append(f)
            prev_base = None
            continue
        if m.shape == (3, 3):  # homography -> local similarity at the base point
            m = homography_to_similarity(m, base_xy)
        obj = obj.crop(obj.split()[3].getbbox())
        s = float(np.hypot(m[0, 0], m[1, 0]))
        ang = float(np.degrees(np.arctan2(m[1, 0], m[0, 0])))
        bx, by = cv2.transform(np.float32([[base_xy]]), m)[0, 0]
        h = max(8, int(round(height_px * s)))
        w = max(4, int(round(obj.width * h / obj.height)))
        o = np.asarray(obj.resize((w, h), Image.Resampling.LANCZOS), np.float32)
        # Tone: the footage's own black and white points (sunny phone video has lifted, warm blacks; a product shot
        # spans 0..255 and looks pasted on). Map the product's range into the frame's.
        small = f[::4, ::4].reshape(-1, 3).astype(np.float32)
        lo, hi = np.percentile(small, 0.5, axis=0), np.percentile(small, 99.5, axis=0)
        o[..., :3] = lo + o[..., :3] / 255.0 * (hi - lo)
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
        # Motion blur along the product's on-screen motion (180-degree shutter = half the per-frame displacement):
        # in pans the whole frame smears, a sharp product is the giveaway.
        if prev_base is not None:
            v = np.array([bx - prev_base[0], by - prev_base[1]], np.float32) * 0.5
            L = float(min(60.0, np.hypot(*v)))
            if L > 1.5:
                k = np.zeros((int(L) * 2 + 1,) * 2, np.float32)
                c = int(L)
                d = v / (np.hypot(*v) + 1e-6) * L / 2
                cv2.line(k, (int(round(c - d[0])), int(round(c - d[1]))), (int(round(c + d[0])), int(round(c + d[1]))), 1.0, 1)
                k /= k.sum()
                y0c, y1c = max(0, int(by - h - L - 4)), min(h0, int(by + L + 4))
                x0c, x1c = max(0, int(bx - w - L - 4)), min(w0, int(bx + w + L + 4))
                if y1c > y0c and x1c > x0c:
                    crop = canvas[y0c:y1c, x0c:x1c].copy()
                    al = crop[..., 3:4] / 255.0
                    pre = np.dstack([crop[..., :3] * al, al])  # blur premultiplied colour
                    pre = cv2.filter2D(pre, -1, k, borderType=cv2.BORDER_CONSTANT)
                    a_b = pre[..., 3:4]
                    crop[..., :3] = pre[..., :3] / np.maximum(a_b, 1e-4)
                    crop[..., 3:4] = a_b * 255.0
                    canvas[y0c:y1c, x0c:x1c] = crop
        prev_base = (bx, by)
        a = canvas[..., 3:4] / 255.0
        if occluders is not None and occluders[idx] is not None:
            vis = 1.0 - np.clip(occluders[idx].astype(np.float32), 0, 1)
            a = a * vis[..., None]
            shadow = shadow * vis
        fr = f.astype(np.float32) * (1 - shadow[..., None])
        fr = fr * (1 - a) + canvas[..., :3] * a
        fr += rng.normal(0, 2.0, fr.shape).astype(np.float32) * a
        out.append(np.clip(fr, 0, 255).astype(np.uint8))
    return out


def track_anchor(
    frames: List[np.ndarray],
    key_idx: int,
    box: Tuple[int, int, int, int],
    person: Optional[Sequence[np.ndarray]] = None,
) -> List[Optional[np.ndarray]]:
    """Per frame, the 3x3 homography mapping the keyframe's surface patch `box` (x0, y0, x1, y1) into that frame,
    or None where the patch is not reliably visible. Only the patch is used (a wider area mixes depths: parallax).
    LK flow frame to frame; SIFT re-acquisition after pans/occlusion; every frame is verified by comparing the
    warped keyframe patch with the frame (NCC), so a drifted track is dropped instead of drawn in the wrong place.
    `person`: optional per-frame person masks (HxW, 1 = person) - points on people are ignored."""
    x0, y0, x1, y1 = box
    key = cv2.cvtColor(frames[key_idx], cv2.COLOR_RGB2GRAY)
    kmask = np.zeros_like(key)
    kmask[y0:y1, x0:x1] = 255
    kpts = cv2.goodFeaturesToTrack(key, 300, 0.005, 4, mask=kmask)
    sift = cv2.SIFT_create()
    ks, kd = sift.detectAndCompute(key, kmask)
    bf = cv2.BFMatcher(cv2.NORM_L2)
    patch = key[y0:y1, x0:x1].astype(np.float32)
    kc = frames[key_idx][y0:y1, x0:x1].reshape(-1, 3).astype(np.float32)
    key_chroma_all = (kc / (kc.sum(1, keepdims=True) + 1e-3)).mean(0)
    h_img, w_img = key.shape

    def bad(i: int, pts: np.ndarray) -> np.ndarray:
        if person is None:
            return np.zeros(len(pts), bool)
        xy = np.clip(pts.reshape(-1, 2).round().astype(int), 0, [w_img - 1, h_img - 1])
        return person[i][xy[:, 1], xy[:, 0]] > 0.3

    def verify(i: int, g: np.ndarray, hm: np.ndarray) -> bool:
        # Warp the frame back into the keyframe patch and compare (person pixels excluded).
        back = cv2.warpPerspective(g, np.linalg.inv(hm), (w_img, h_img), flags=cv2.INTER_LINEAR)[y0:y1, x0:x1].astype(np.float32)
        valid = back > 0
        if person is not None:
            pm = cv2.warpPerspective(person[i].astype(np.float32), np.linalg.inv(hm), (w_img, h_img))[y0:y1, x0:x1]
            valid &= pm < 0.3
        if valid.mean() < 0.4:
            return False
        a, b = patch[valid] - patch[valid].mean(), back[valid] - back[valid].mean()
        if float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-6)) <= 0.5:
            return False
        # Colour signature too: chromaticity (exposure-independent) of the surface must match the keyframe's.
        cb = cv2.warpPerspective(frames[i], np.linalg.inv(hm), (w_img, h_img))[y0:y1, x0:x1][valid].astype(np.float32)
        chroma = lambda px: (px / (px.sum(1, keepdims=True) + 1e-3)).mean(0)
        return float(np.abs(chroma(cb) - key_chroma_all).max()) < 0.03

    def sane(hm: Optional[np.ndarray]) -> bool:
        if hm is None:
            return False
        c = np.float32([[[(x0 + x1) / 2, (y0 + y1) / 2]]])
        j = cv2.perspectiveTransform(c + np.float32([[[1, 0]]]), hm) - cv2.perspectiveTransform(c, hm)
        k = cv2.perspectiveTransform(c + np.float32([[[0, 1]]]), hm) - cv2.perspectiveTransform(c, hm)
        sx, sy = float(np.linalg.norm(j)), float(np.linalg.norm(k))
        return 0.4 < sx < 2.5 and 0.4 < sy < 2.5 and 0.6 < sx / sy < 1.7

    out: List[Optional[np.ndarray]] = []
    prev, cur_k, cur = None, None, None  # cur_k: points in keyframe coords, cur: same points in the previous frame
    for i, f in enumerate(frames):
        g = cv2.cvtColor(f, cv2.COLOR_RGB2GRAY)
        hm = None
        if cur is not None and len(cur) >= 12:
            nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev, g, cur, None, winSize=(21, 21), maxLevel=4)
            back, st2, _ = cv2.calcOpticalFlowPyrLK(g, prev, nxt, None, winSize=(21, 21), maxLevel=4)
            ok = (st[:, 0] == 1) & (st2[:, 0] == 1) & (np.linalg.norm(back - cur, axis=2)[:, 0] < 0.8) & ~bad(i, nxt)
            if ok.sum() >= 12:
                hm, inl = cv2.findHomography(cur_k[ok], nxt[ok], cv2.RANSAC, 2.0)
                if hm is not None and inl.sum() >= 10:
                    keep = np.flatnonzero(ok)[inl[:, 0] == 1]
                    cur_k, cur = cur_k[keep], nxt[keep]
                else:
                    hm = None
        if not (sane(hm) and verify(i, g, hm)):
            hm = None
            fs, fd = sift.detectAndCompute(g, None)
            if fd is not None and kd is not None and len(fs) > 10:
                good = [a for a, b in (p for p in bf.knnMatch(kd, fd, k=2) if len(p) == 2) if a.distance < 0.75 * b.distance]
                src = np.float32([ks[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
                dst = np.float32([fs[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
                keepm = ~bad(i, dst) if len(good) else np.zeros(0, bool)
                if keepm.sum() >= 12:
                    cand, inl = cv2.findHomography(src[keepm], dst[keepm], cv2.RANSAC, 3.0)
                    if cand is not None and inl.sum() >= 12 and sane(cand) and verify(i, g, cand):
                        hm = cand
            if hm is not None:  # re-seed LK points from the keyframe through the new homography
                cur_k = kpts.copy()
                cur = cv2.perspectiveTransform(kpts, hm)
            else:
                cur_k = cur = None
        out.append(hm)
        prev = g
    return out


def bridge_gaps(
    frames: List[np.ndarray],
    hs: List[Optional[np.ndarray]],
    cuts: Sequence[int],
    person: Optional[Sequence[np.ndarray]] = None,
    max_extrap: int = 45,
) -> List[Optional[np.ndarray]]:
    """Fill frames where `track_anchor` lost the surface (pans, something in front) inside each take, using the
    camera's frame-to-frame motion (background features, people excluded): gaps between two found frames are chained
    from both ends and cross-faded so both ends land exactly; before the first / after the last found frame of a
    take the chain runs at most `max_extrap` frames. Never crosses a cut. Occlusion is handled at compositing."""
    n = len(frames)
    gray = [cv2.cvtColor(f, cv2.COLOR_RGB2GRAY) for f in frames]

    def motion(i: int, j: int) -> np.ndarray:  # homography frame i -> frame j (adjacent)
        m = None if person is None else (person[i] < 0.3).astype(np.uint8) * 255
        p = cv2.goodFeaturesToTrack(gray[i], 400, 0.01, 8, mask=m)
        if p is None or len(p) < 10:
            return np.eye(3)
        q, st, _ = cv2.calcOpticalFlowPyrLK(gray[i], gray[j], p, None, winSize=(21, 21), maxLevel=4)
        ok = st[:, 0] == 1
        if ok.sum() < 10:
            return np.eye(3)
        hm, _ = cv2.findHomography(p[ok], q[ok], cv2.RANSAC, 2.0)
        return hm if hm is not None else np.eye(3)

    out = list(hs)
    bounds = list(cuts) + ([n] if cuts[-1] != n else [])
    for a, b in zip(bounds, bounds[1:]):
        found = [i for i in range(a, b) if hs[i] is not None]
        if not found:
            continue
        # interior gaps: chain forward from the left end and backward from the right end, cross-fade
        for l, r in zip(found, found[1:]):
            if r - l < 2:
                continue
            fwd, h = {}, hs[l]
            for i in range(l + 1, r):
                h = motion(i - 1, i) @ h
                fwd[i] = h
            h = hs[r]
            for i in range(r - 1, l, -1):
                h = motion(i + 1, i) @ h
                t = (i - l) / (r - l)
                bh = h / h[2, 2]
                fh = fwd[i] / fwd[i][2, 2]
                out[i] = fh * (1 - t) + bh * t
        # ends of the take
        h = hs[found[0]]
        for i in range(found[0] - 1, max(a, found[0] - max_extrap) - 1, -1):
            h = motion(i + 1, i) @ h
            out[i] = h
        h = hs[found[-1]]
        for i in range(found[-1] + 1, min(b, found[-1] + max_extrap + 1)):
            h = motion(i - 1, i) @ h
            out[i] = h
    return out
