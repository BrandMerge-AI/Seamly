"""Run: python tests/test_person_mask.py  (needs the sample video and a GPU or patience)"""
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from raul_gateway_8gb.person_mask import depth_maps, occluder_mask, person_masks

VID = r"C:\Users\eradu\Downloads\VID-20261207-WA0026.mp4"
START = 135  # 4.5 s: one woman centred, caption "FACEM AVIOANE DIN" across her chest

cap = cv2.VideoCapture(VID)
cap.set(cv2.CAP_PROP_POS_FRAMES, START)
frames = [cv2.cvtColor(cap.read()[1], cv2.COLOR_BGR2RGB) for _ in range(10)]
h, w = frames[0].shape[:2]

masks = person_masks(frames)
assert len(masks) == 10
for m in masks:
    assert m.shape == (h, w) and m.dtype == np.float32, (m.shape, m.dtype)
    assert 0 <= m.min() and m.max() <= 1
    assert m[int(h * 0.55):int(h * 0.8), int(w * 0.3):int(w * 0.6)].mean() > 0.9, "person in the middle"
    assert m[: int(h * 0.3)].mean() < 0.02, "sky/building above her head is not person"
    # caption band is overlaid text, not a person: off the body (right of her) it must stay ~0
    assert m[int(h * 0.7):int(h * 0.75), int(w * 0.9):].mean() < 0.05, "caption/background at right"
assert all(np.abs(a - b).mean() < 0.02 for a, b in zip(masks, masks[1:])), "flicker between frames"

depth = depth_maps(frames)
assert len(depth) == 10 and depth[0].shape == (h, w) and depth[0].dtype == np.float16
d = depth[0].astype(np.float32)
assert d[int(h * 0.6):int(h * 0.8), int(w * 0.3):int(w * 0.6)].mean() > d[: int(h * 0.15)].mean() + 0.3, "person closer than sky"

# a ledge point right beside her shoulder: her matte is kept, depth adds nothing far from her
occ = occluder_mask(depth[0], masks[0], (60, 560), 40)
assert occ.shape == (h, w) and occ.dtype == np.float32 and 0 <= occ.min() and occ.max() <= 1
assert np.array_equal(occ[:400], masks[0][:400]), "outside the window it is just the person mask"
occ0 = occluder_mask(depth[0], None, (60, 560), 40)
assert occ0[: int(h * 0.3)].max() == 0
print("ok")
