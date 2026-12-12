"""Run: python tests/test_vace_crop.py"""
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from radu_heavy_node_16gb_vram.vace_runner import mask_crop_box

W, H = 832, 480


def mask(box):
    m = Image.new("L", (W, H), 0)
    if box:
        m.paste(255, box)
    return m


def check(box):
    x0, y0, x1, y1 = box
    assert 0 <= x0 < x1 <= W and 0 <= y0 < y1 <= H, box
    assert (x1 - x0) % 16 == 0 and (y1 - y0) % 16 == 0, box
    return box


# soda can on the desk: crop must contain it, be >= 256 per side and far smaller than the frame
can = (374, 312, 624, 408)
b = check(mask_crop_box([mask(can)], W, H))
assert b[0] <= can[0] and b[1] <= can[1] and b[2] >= can[2] and b[3] >= can[3], b
assert min(b[2] - b[0], b[3] - b[1]) >= 256 and (b[2] - b[0]) * (b[3] - b[1]) < W * H * 0.5, b

# mask in the corner: box is shifted inside the frame, not cut
b = check(mask_crop_box([mask((800, 450, 832, 480))], W, H))
assert b[2] == W and b[3] == H, b

# mask moving across frames: the union is covered
b = check(mask_crop_box([mask((100, 100, 150, 150)), mask((300, 120, 350, 170))], W, H))
assert b[0] <= 100 and b[2] >= 350, b

# empty or huge mask: whole frame
assert mask_crop_box([mask(None)], W, H) == (0, 0, W, H)
assert mask_crop_box([mask((0, 0, W, H))], W, H) == (0, 0, W, H)
print("ok")

# can (0.4 w/h) fitted into the planner's wide desk box: narrow, same bottom, centred, inside
from radu_heavy_node_16gb_vram.vlm_director import fit_box_to_object
desk = [0.45, 0.65, 0.75, 0.85]
c = fit_box_to_object(desk, 0.4, 1280, 720)
assert abs(c[3] - 0.85) < 1e-6 and abs((c[0] + c[2]) / 2 - 0.60) < 1e-3, c
px_w, px_h = (c[2] - c[0]) * 1280, (c[3] - c[1]) * 720
assert abs(px_w / px_h - 0.4) < 0.01 and c[0] >= desk[0] and c[1] >= desk[1], c
# very wide object in a narrow box: width-limited, still inside
c = fit_box_to_object([0.4, 0.2, 0.5, 0.8], 3.0, 1280, 720)
assert c[0] >= 0.4 - 1e-6 and c[2] <= 0.5 + 1e-6 and c[1] >= 0.2, c
print("fit ok")


# chained-window schedule (mirrors vace_runner._run_diffusers_chained): full-length windows spread evenly,
# covering every frame, overlap >= 4, padding never cuts a short single window
def sched(total_f, win_len, overlap=4):
    n_win = max(1, -(-(total_f - overlap) // (win_len - overlap)))
    starts = [round(i * (total_f - win_len) / (n_win - 1)) for i in range(n_win)] if n_win > 1 else [0]
    out, prev_end = [], 0
    for c in starts:
        e = min(total_f, c + win_len)
        out.append((c, e, prev_end - c))
        prev_end = e
    return out


for win in (81, 49):
    for n in range(1, 400):
        s = sched(n, win)
        assert s[0][0] == 0 and s[-1][1] == n, (n, s)
        assert all(ctx >= 4 for _, _, ctx in s[1:]), (n, s)
        assert all(e - c == win for c, e, _ in s) or len(s) == 1, (n, s)
        L = s[0][1] - s[0][0]
        assert max(17, (L + 2) // 4 * 4 + 1) >= L, n  # padding never cuts
print(sched(160, 81), sched(240, 81))
print("schedule ok")
