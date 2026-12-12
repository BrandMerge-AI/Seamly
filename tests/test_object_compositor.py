"""Run: python tests/test_object_compositor.py"""
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from raul_gateway_8gb.object_compositor import composite_object, homography_to_similarity

# motion blur follows on-screen motion; blacks are lifted to the frame's black point
frames = [np.full((200, 200, 3), [180, 160, 120], np.uint8) for _ in range(3)]
for f in frames:
    f[0, 0] = [60, 50, 40]
obj = Image.new("RGBA", (20, 40), (0, 0, 0, 255))
tr = [np.array([[1, 0, 0], [0, 1, 0]], float), np.array([[1, 0, 30], [0, 1, 0]], float), np.array([[1, 0, 30], [0, 1, 0]], float)]
out = composite_object(frames, obj, (80, 150), 40, tr)
body = lambda o, f: (np.abs(o[115:130].astype(int) - f[115:130].astype(int)).sum(2) > 10).any(0).sum()
assert body(out[1], frames[1]) > body(out[2], frames[2]) + 5
assert out[2][115:130, 105:115].min() >= 40

# occluder hides the product
occ = [None, None, np.ones((200, 200), np.float32)]
out = composite_object(frames, obj, (80, 150), 40, tr, occ)
assert np.abs(out[2].astype(int) - frames[2].astype(int)).max() <= 8  # only grain-free original left

# homography -> similarity keeps the base point exact
hm = np.array([[1.1, 0.05, 10], [0.02, 0.95, -5], [1e-4, 2e-5, 1]])
m = homography_to_similarity(hm, (390, 568))
assert np.allclose(m @ [390, 568, 1], cv2.perspectiveTransform(np.float32([[[390, 568]]]), hm)[0, 0], atol=0.05)
print("ok")
