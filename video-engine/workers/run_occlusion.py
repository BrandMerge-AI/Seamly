"""GPU occlusion worker (runs in venv_sam2): computes per-frame person alpha (RVM MobileNetV3)
and relative inverse depth (Depth-Anything-V2-Small) on a 720p proxy slice, then exits so all
VRAM is released back to the OS.
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from raul_gateway_8gb.person_mask import depth_maps, person_masks  # noqa: E402


def _read_rgb_frames(video_path: str) -> list[np.ndarray]:
    cap = cv2.VideoCapture(video_path)
    frames = []
    while True:
        ok, bgr = cap.read()
        if not ok:
            break
        frames.append(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    cap.release()
    return frames


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--video", required=True)
    p.add_argument("--out", required=True)
    args = p.parse_args()

    frames = _read_rgb_frames(args.video)
    if not frames:
        raise RuntimeError(f"No frames decoded from {args.video}")

    person = np.stack([m.astype(np.float16) for m in person_masks(frames)], axis=0)
    depth = np.stack([d.astype(np.float16) for d in depth_maps(frames)], axis=0)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    np.savez(args.out, person=person, depth=depth)


if __name__ == "__main__":
    main()
