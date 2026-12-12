"""Stand a round product (3D lathe from one photo) on a surface throughout a video, keeping the audio.

Usage: place_round_product.py <video> <product_photo> <ref_time_s> <base_x> <base_y> <height_px> <out.mp4>
(base_x, base_y, height_px: where the product stands and how tall it is, in the frame at ref_time_s)

Every frame is matched to that reference frame (object_compositor.track_to_reference); frames where the surface
is not found get no product. Nothing passes in front of the product (no person mask yet).
"""
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from raul_gateway_8gb.object_compositor import composite_object, track_to_reference  # noqa: E402
from tools.lathe_turntable import LatheProduct  # noqa: E402

video, photo_path, ref_t, bx, by, height, out_path = sys.argv[1], sys.argv[2], *map(float, sys.argv[3:7]), sys.argv[7]
probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate",
                        "-of", "csv=p=0", video], capture_output=True, text=True, check=True).stdout.strip().split(",")
W, H, fps = int(probe[0]), int(probe[1]), probe[2]
raw = subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                     capture_output=True, check=True).stdout
frames = [np.frombuffer(raw[i * W * H * 3:(i + 1) * W * H * 3], np.uint8).reshape(H, W, 3) for i in range(len(raw) // (W * H * 3))]
del raw
num, den = map(float, fps.split("/"))
ref = frames[int(round(ref_t * num / den))]

tr = track_to_reference(ref, frames, (0, max(0, int(by - 200)), W, min(H, int(by + 200))))  # whole surface band: a small patch has too few features
print(f"{len(frames)} frames, product placed in {sum(m is not None for m in tr)}")

# Yaw: the side of the product facing the camera follows the viewing ray (pinhole, f ~ 1.07 x width for a phone).
# shortcut: ignores camera translation along the surface; upgrade with a real camera solve.
prod = LatheProduct(cv2.cvtColor(cv2.imread(photo_path), cv2.COLOR_BGR2RGB))
f_px = 1.07 * W
sprites = []
for m in tr:
    if m is None:
        sprites.append(None)
        continue
    x = float(cv2.transform(np.float32([[[bx, by]]]), m)[0, 0, 0])
    yaw = -(np.arctan((x - W / 2) / f_px) - np.arctan((bx - W / 2) / f_px))
    sprites.append(Image.fromarray(prod.render(yaw, 0.4).astype(np.uint8), "RGBA"))
out = composite_object(frames, [s or Image.new("RGBA", (1, 1)) for s in sprites], (bx, by), height, tr)

enc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", fps,
                        "-i", "-", "-i", video, "-map", "0:v", "-map", "1:a?", "-c:v", "libx264", "-crf", "16",
                        "-pix_fmt", "yuv420p", "-c:a", "copy", "-shortest", out_path], stdin=subprocess.PIPE)
for f in out:
    enc.stdin.write(f.tobytes())
enc.stdin.close()
enc.wait()
np.save(out_path.replace(".mp4", "_found.npy"), np.array([m is not None for m in tr]))
