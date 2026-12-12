"""
Occluders for compositing an object *behind* the scene (`raul_gateway_8gb/person_mask.py`)
=========================================================================================

- `person_masks`: soft per-frame people alpha (hair strands included) from Robust Video
  Matting (MobileNetV3, 15 MB TorchScript). RVM is recurrent, so frames must be one
  contiguous clip; its state is reset at hard cuts and primed on each shot's first frames.
- `depth_maps`: per-frame relative inverse depth (bigger = closer) from Depth Anything V2 Small.
- `occluder_mask`: anything clearly closer than the surface at the object's base, OR the person alpha.
"""

from __future__ import annotations

import cv2
import numpy as np
import torch

RVM_URL = "https://github.com/PeterL1n/RobustVideoMatting/releases/download/v1.0.0/rvm_mobilenetv3_fp32.torchscript"
DEPTH_MODEL = "depth-anything/Depth-Anything-V2-Small-hf"
RVM_RATIO = 0.5  # RVM downsample_ratio; 0.4-0.6 looked the same on 576x1024 close-ups
CHUNK = 8  # frames per model call
CUT_THRESHOLD = 38.0  # median per-pixel jump (0-255) between consecutive 36x64 thumbnails

_models: dict = {}
_dev = "cuda" if torch.cuda.is_available() else "cpu"


def _rvm():
    if "rvm" not in _models:
        path = f"{torch.hub.get_dir()}/checkpoints/rvm_mobilenetv3_fp32.torchscript"
        import os
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            torch.hub.download_url_to_file(RVM_URL, path)
        _models["rvm"] = torch.jit.load(path, map_location=_dev).eval()
    return _models["rvm"]


def _depth_net():
    if "depth" not in _models:
        from transformers import AutoModelForDepthEstimation
        _models["depth"] = AutoModelForDepthEstimation.from_pretrained(DEPTH_MODEL).to(_dev).eval()
    return _models["depth"]


def shots(frames: list[np.ndarray]) -> list[tuple[int, int]]:
    """[start, end) frame ranges between hard cuts. Median (not mean) diff so caption changes don't count."""
    small = [cv2.resize(f, (36, 64), interpolation=cv2.INTER_AREA).astype(np.float32) for f in frames]
    cuts = [i for i in range(1, len(small)) if np.median(np.abs(small[i] - small[i - 1]).max(2)) > CUT_THRESHOLD]
    edges = [0, *cuts, len(frames)]
    return list(zip(edges[:-1], edges[1:]))


def _deflicker(seq: list[np.ndarray], spans: list[tuple[int, int]], max_change: float) -> list[np.ndarray]:
    """[1,2,1]/4 temporal blur within a shot, kept only where it moves a pixel by < max_change,
    so small flicker is removed but real motion edges are not dragged."""
    out = list(seq)
    for a, b in spans:
        for i in range(a + 1, b - 1):
            s = 0.5 * seq[i].astype(np.float32) + 0.25 * (seq[i - 1].astype(np.float32) + seq[i + 1].astype(np.float32))
            cur = seq[i].astype(np.float32)
            out[i] = np.where(np.abs(s - cur) < max_change, s, cur).astype(seq[i].dtype)
    return out


def _to_tensor(frames: list[np.ndarray]) -> torch.Tensor:
    return torch.from_numpy(np.stack(frames)).to(_dev).permute(0, 3, 1, 2).float() / 255


@torch.inference_mode()
def person_masks(frames: list[np.ndarray]) -> list[np.ndarray]:
    """RGB uint8 HxWx3 frames of ONE contiguous clip -> float32 HxW alpha in [0,1], 1 = person."""
    if not frames:
        return []
    net, spans, out = _rvm(), shots(frames), []
    for a, b in spans:
        rec = [None] * 4
        # prime the recurrent state on the shot's first frames, then run the shot from its start.
        # One frame per call: the TorchScript export fails when given a state from a [B,T,...] call.
        for i in [*range(a, min(b, a + CHUNK)), *range(a, b)]:
            _, pha, *rec = net(_to_tensor(frames[i:i + 1]), *rec, RVM_RATIO)
            if len(out) < i + 1:
                out.append(pha[0, 0].cpu().numpy())
            else:
                out[i] = pha[0, 0].cpu().numpy()
    out = _deflicker(out, spans, 0.15)
    if _dev == "cuda":
        torch.cuda.empty_cache()
    return [m.clip(0, 1).astype(np.float32) for m in out]


@torch.inference_mode()
def depth_maps(frames: list[np.ndarray]) -> list[np.ndarray]:
    """RGB uint8 HxWx3 frames -> float16 HxW relative inverse depth (bigger = closer),
    normalized per frame so its 2nd..98th percentile spans 0..1, deflickered within shots."""
    if not frames:
        return []
    net = _depth_net()
    h, w = frames[0].shape[:2]
    s = 518 / min(h, w)  # DA-V2 native short side; both sides multiples of 14
    size = (round(h * s / 14) * 14, round(w * s / 14) * 14)
    mean = torch.tensor([0.485, 0.456, 0.406], device=_dev).view(1, 3, 1, 1)
    std = torch.tensor([0.229, 0.224, 0.225], device=_dev).view(1, 3, 1, 1)
    out = []
    for c in range(0, len(frames), CHUNK):
        x = torch.nn.functional.interpolate(_to_tensor(frames[c:c + CHUNK]), size=size, mode="bicubic", align_corners=False)
        with torch.autocast(_dev, dtype=torch.float16, enabled=_dev == "cuda"):
            d = net(pixel_values=(x - mean) / std).predicted_depth.float()
        lo, hi = torch.quantile(d.flatten(1), torch.tensor([0.02, 0.98], device=_dev), dim=1)
        d = (d - lo[:, None, None]) / (hi - lo).clamp_min(1e-6)[:, None, None]
        d = torch.nn.functional.interpolate(d[:, None], size=(h, w), mode="bilinear", align_corners=False)[:, 0]
        out += list(d.half().cpu().numpy())
    out = _deflicker(out, shots(frames), 0.05)
    if _dev == "cuda":
        torch.cuda.empty_cache()
    return out


def surface_depth(depth: np.ndarray, person: np.ndarray | None, base_xy: tuple[float, float], radius_px: int) -> float | None:
    """Inverse depth of the surface at base_xy: 30th percentile (= the far side, robust when an occluder covers up to
    ~70 % of it) of a thin strip along the base row, ignoring people standing on it right now. None if not measurable."""
    h, w = depth.shape
    x, y = int(round(base_xy[0])), int(round(base_xy[1]))
    if not (0 <= x < w and 0 <= y < h):
        return None
    x0, x1 = max(0, x - radius_px), min(w, x + radius_px)
    r = max(4, radius_px // 2)
    strip = depth[max(0, y - 3):y + 3, max(0, x - r):x + r].astype(np.float32)
    pstrip = None if person is None else person[max(0, y - 3):y + 3, max(0, x - r):x + r] > 0.5
    sample = strip.ravel() if pstrip is None else strip[~pstrip]
    if sample.size < 8:  # base covered by a person: use the whole base row of the window
        strip = depth[max(0, y - 3):y + 3, x0:x1].astype(np.float32)
        sample = strip.ravel() if person is None else strip[~(person[max(0, y - 3):y + 3, x0:x1] > 0.5)]
    return float(np.percentile(sample, 30)) if sample.size >= 8 else None


def occluder_mask(depth: np.ndarray, person: np.ndarray | None, base_xy: tuple[float, float], radius_px: int,
                  margin: float = 0.12, feather_px: int = 3, surface: float | None = None) -> np.ndarray:
    """float32 HxW in [0,1], 1 = something in front of the surface point base_xy (where the object stands).
    Depth is only evaluated where the object can be: x within +-radius_px, from radius_px above the base down to
    the base row (anything below the base, e.g. the ledge's front face, is closer but never covers the object).
    The rest is the person mask (or 0). `surface`: the surface's inverse depth if known (e.g. remembered from the
    last frame where the base was clear) - needed when a non-person object covers the whole base."""
    h, w = depth.shape
    out = np.zeros((h, w), np.float32) if person is None else person.astype(np.float32).copy()
    x, y = int(round(base_xy[0])), int(round(base_xy[1]))
    x0, x1, y0, y1 = max(0, x - radius_px), min(w, x + radius_px), max(0, y - radius_px), min(h, y + 3)
    if x0 >= x1 or y0 >= y1:
        return out
    d = depth[y0:y1, x0:x1].astype(np.float32)
    p = None if person is None else person[y0:y1, x0:x1] > 0.5
    if surface is None:
        surface = surface_depth(depth, person, base_xy, radius_px)
    if surface is None:
        return out
    thr = surface * (1 + margin) + 0.02  # absolute term: normalized far surfaces sit near 0
    occ = np.clip((d - thr) / 0.03, 0, 1)
    if feather_px:
        occ = cv2.GaussianBlur(occ, (0, 0), feather_px)
    if p is not None:
        # inside / right next to a person the matte's hair edge is far tighter than depth's blur halo
        near = cv2.dilate(p.astype(np.uint8), np.ones((2 * feather_px + 9,) * 2, np.uint8)) > 0
        occ[near] = 0
    out[y0:y1, x0:x1] = np.maximum(out[y0:y1, x0:x1], occ)
    return out
