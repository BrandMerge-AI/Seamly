"""Runs each GPU worker through the dispatcher on synthetic clips with known answers, and checks
VRAM is back to idle after every stage. Run from repo root:  python video-engine/test_workers.py [names...]
names: cotracker sam2 dino esrgan rife (default: all)
"""
import asyncio
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import dispatcher  # noqa: E402
from shared.schemas import BBox  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / ".e2e_out" / "workers"
W, H = 1280, 720


def vram_used_mb() -> int:
    q = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                       capture_output=True, text=True)
    return int(q.stdout.split()[0])


def write_clip(path: Path, frames, fps=30):
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (W, H))
    for f in frames:
        vw.write(f)
    vw.release()


def ball_clip(n=90):
    rng = np.random.default_rng(1)
    bg = cv2.GaussianBlur(rng.integers(60, 200, (H, W, 3), np.uint8), (0, 0), 3)
    centers = [(200 + 8 * i, 360 + int(80 * np.sin(i / 15))) for i in range(n)]
    frames = []
    for c in centers:
        f = bg.copy()
        cv2.circle(f, c, 60, (30, 30, 230), -1)
        cv2.circle(f, (c[0] - 20, c[1] - 20), 15, (140, 140, 255), -1)  # highlight: looks more like a ball
        frames.append(f)
    return frames, centers


async def t_cotracker():
    rng = np.random.default_rng(0)
    tex = cv2.GaussianBlur(rng.integers(0, 255, (H + 200, W + 400, 3), np.uint8), (0, 0), 2)
    n = 100  # > one 60-frame window
    write_clip(OUT / "plane.mp4", [np.ascontiguousarray(tex[100 - i:100 - i + H, 300 - 2 * i:300 - 2 * i + W])
                                   for i in range(n)])
    box = BBox(x=500, y=250, w=240, h=180)
    c = await dispatcher.track_cotracker(str(OUT / "plane.mp4"), box, OUT / "corners.json")
    err = np.abs(c[-1] - (c[0] + [2 * (n - 1), n - 1])).max()
    print(f"  {len(c)} frames, corner error after {n - 1} frames: {err:.2f}px")
    assert len(c) == n and err < 3


async def t_sam2(prompt=""):
    frames, centers = ball_clip()
    write_clip(OUT / "ball.mp4", frames)
    box = None if prompt else BBox(x=centers[0][0] - 60, y=centers[0][1] - 60, w=120, h=120)
    mask, info = await dispatcher.segment_sam2(str(OUT / "ball.mp4"), OUT, prompt=prompt, box=box)
    cap = cv2.VideoCapture(mask)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.set(cv2.CAP_PROP_POS_FRAMES, n - 1)
    last = cap.read()[1][..., 0] > 127
    truth = np.zeros((H, W), np.uint8)
    cv2.circle(truth, centers[-1], 60, 1, -1)
    iou = (last & (truth > 0)).sum() / (last | (truth > 0)).sum()
    print(f"  detection {info['detection']}\n  {info['frames']} frames, last-frame IoU {iou:.3f}, "
          f"worker peak VRAM {info['peak_vram_mb']} MB")
    assert info["frames"] == n == len(frames) and iou > 0.85 and info["boxes"][-1]


async def t_esrgan():
    src, dst = OUT / "esr_in", OUT / "esr_out"
    src.mkdir(exist_ok=True)
    frames, _ = ball_clip(3)
    for i, f in enumerate(frames):
        cv2.imwrite(str(src / f"{i:08d}.png"), cv2.resize(f, (832, 480)))
    p = await dispatcher.upscale_esrgan(src, dst)
    print("  " + p.stdout.strip().replace("\n", "\n  "))
    outs = sorted(dst.glob("*.png"))
    assert len(outs) == 3 and cv2.imread(str(outs[0])).shape == (960, 1664, 3)


async def t_rife():
    src, dst = OUT / "rife_in", OUT / "rife_out"
    src.mkdir(exist_ok=True)
    for i in range(81):  # square moving 16px per 16fps frame
        f = np.zeros((480, 832, 3), np.uint8)
        f[200:260, 20 + 8 * i:80 + 8 * i] = 255
        cv2.imwrite(str(src / f"{i:08d}.png"), f)
    n = round(81 * 30 / 16)
    await dispatcher.run_rife(src, dst, n)
    outs = sorted(dst.glob("*.png"))
    xs = []
    for k in (0, 15, 30):
        m = cv2.imread(str(outs[k]))[..., 0] > 127
        xs.append(np.nonzero(m.any(0))[0].mean())
    want = [50 + 8 * (k * 16 / 30) for k in (0, 15, 30)]  # output k at source time k/30s
    print(f"  {len(outs)} frames on Vulkan GPU {dispatcher.rife_gpu_id()}, square x {np.round(xs, 1)} vs {np.round(want, 1)}")
    assert len(outs) == n and np.abs(np.subtract(xs, want)).max() < 3


TESTS = {"cotracker": t_cotracker, "sam2": t_sam2, "dino": lambda: t_sam2("red ball"), "esrgan": t_esrgan, "rife": t_rife}


async def main(names):
    OUT.mkdir(parents=True, exist_ok=True)
    for name in names:
        t0 = time.time()
        print(f"{name}:")
        await TESTS[name]()
        print(f"  ok in {time.time() - t0:.1f}s, VRAM in use after exit: {vram_used_mb()} MB")
    print("OK")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:] or list(TESTS)))
