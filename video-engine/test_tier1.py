"""Tracker self-check: python video-engine/test_tier1.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from shared.schemas import BBox  # noqa: E402
from tier1_planar import stabilize, track_corners  # noqa: E402

rng = np.random.default_rng(0)
tex = cv2.GaussianBlur(rng.integers(0, 255, (900, 1500, 3), np.uint8), (0, 0), 2)
box = BBox(x=500, y=250, w=240, h=180)

# 1. textured plane panning 2px right, 1px down per frame -> corners follow exactly
pan = [np.ascontiguousarray(tex[100 - i:820 - i, 100 - 2 * i:1380 - 2 * i]) for i in range(30)]
c = track_corners(pan, box)
err = np.abs(c[-1] - (c[0] + [2 * 29, 29])).max()
print(f"pan: corner error after 29 frames = {err:.2f}px")
assert err < 1.0

# 2. flat box with a line sweeping through it -> no texture of the plane itself: corners hold
flat = []
for i in range(30):
    f = np.full((720, 1280, 3), 128, np.uint8)
    cv2.line(f, (0, 200 + 10 * i), (1280, 400 + 10 * i), (255, 0, 255), 3)
    flat.append(f)
c = track_corners(flat, box)
drift = np.abs(c[-1] - c[0]).max()
print(f"moving line over flat box: drift = {drift:.2f}px")
assert drift < 2.0
# 3. external tracker (CoTracker) output with a wild jump at frame 2 -> held at the last good pose
q0 = np.float32([[500, 250], [740, 250], [740, 430], [500, 430]])
raw = [q0, q0 + 1, q0 + [5000, 0], q0 + 2]
st = stabilize(raw, box)
assert np.array_equal(st[2], raw[1]) and np.array_equal(st[3], raw[3]), st
print("stabilize: 5000px jump held, recovery accepted")
print("OK")
