"""End-to-end check: 4K source -> slice -> crop -> mock /inpaint -> feathered composite -> splice.

Run from repo root:  python video-engine/test_e2e.py   (outputs land in .e2e_out/)
Starts the mock AI server on :8001 itself if it isn't already running.
"""
import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("USE_REAL_WORKERS", "false")  # fast by default even when .env enables real workers
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import httpx  # noqa: E402

from shared.schemas import BBox  # noqa: E402
from slicer import FFMPEG, extract_slice, frame_range, probe, read_frames, run, splice  # noqa: E402
from ai_client import AI_SERVER  # noqa: E402
from tier2_composite import plan_crop, run_tier2  # noqa: E402

START, END = 2.0, 7.0
PROXY = (1280, 720)
BOX = BBox(x=500, y=250, w=240, h=180)  # proxy coords


def psnr(a, b):
    mse = np.mean((a.astype(np.float32) - b.astype(np.float32)) ** 2)
    return 99.0 if mse == 0 else 10 * np.log10(255 ** 2 / mse)


def frame_at(path, info, idx):
    for i, f in enumerate(read_frames(path, info)):
        if i == idx:
            return f
    raise IndexError(idx)


def ensure_server():
    try:
        httpx.get(f"{AI_SERVER}/health", timeout=1)
        return None
    except httpx.TransportError:
        pass
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "mock_ai_server.main:app", "--port", "8001"],
                            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            httpx.get(f"{AI_SERVER}/health", timeout=1)
            return proc
        except httpx.TransportError:
            time.sleep(0.2)
    proc.kill()
    raise RuntimeError("mock server did not start")


def make_test_media(tmp: Path) -> tuple[str, str]:
    """10s 4K30 h264 test pattern with audio + an RGBA 'BRAND' logo PNG."""
    src, product = str(tmp / "src_4k.mp4"), str(tmp / "product.png")
    print("generating 10s 4K30 source with audio...")
    run([FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=3840x2160:rate=30:duration=10",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=10", "-c:v", "libx264", "-preset", "ultrafast",
         "-crf", "18", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
         "-color_trc", "bt709", "-color_range", "tv", "-c:a", "aac", "-shortest", src])
    png = np.zeros((256, 256, 4), np.uint8)
    cv2.circle(png, (128, 128), 120, (0, 0, 255, 255), -1)
    cv2.putText(png, "BRAND", (40, 145), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (255, 255, 255, 255), 4)
    cv2.imwrite(product, png)
    return src, product


def main():
    tmp = ROOT / ".e2e_out"
    tmp.mkdir(exist_ok=True)
    src, product = make_test_media(tmp)
    server = ensure_server()
    try:
        t0 = time.time()
        slice_mp4 = extract_slice(src, START, END, str(tmp / "slice.mp4"))
        edited = asyncio.run(run_tier2(slice_mp4, BOX, PROXY, "place the soda can on the table", product,
                                       str(tmp / "slice_edited.mp4"), str(tmp / "work")))
        out = splice(src, edited, START, END, str(tmp / "final.mp4"))
        print(f"pipeline: {time.time() - t0:.1f}s")
    finally:
        if server:
            server.kill()

    a, b = probe(src), probe(out)
    for k in ("width", "height", "fps", "nb_frames", "codec", "pix_fmt", "color_space", "audio_codec"):
        assert a[k] == b[k], f"{k}: {a[k]} != {b[k]}"
    assert abs(a["duration"] - b["duration"]) < 1 / float(a["fps"]) + 1e-3, (a["duration"], b["duration"])

    s, e = frame_range(a, START, END)
    (bx, by, bw, bh), (cx, cy, cw, ch) = plan_crop(BOX, PROXY, (a["width"], a["height"]))
    mid = (s + e) // 2
    fa, fb = frame_at(src, a, mid), frame_at(out, b, mid)
    inside = psnr(fa[by:by + bh, bx:bx + bw], fb[by:by + bh, bx:bx + bw])
    outside = psnr(fa[:cy], fb[:cy])  # strip above the crop: must be untouched
    untouched = psnr(frame_at(src, a, s - 5), frame_at(out, b, s - 5))
    print(f"PSNR  edited box: {inside:.1f}dB  outside crop: {outside:.1f}dB  before slice: {untouched:.1f}dB")
    assert inside < 20, "bbox region was not modified"
    assert outside > 38 and untouched > 38, "pixels outside the edit changed too much"
    cv2.imwrite(str(tmp / "compare_mid.jpg"), np.hstack([fa, fb])[::4, ::4])
    print(f"OK - final 4K: {out}  side-by-side: {tmp / 'compare_mid.jpg'}")


if __name__ == "__main__":
    main()
