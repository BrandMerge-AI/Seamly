"""Stand a round product (3D lathe from one photo) on a surface throughout a video, keeping the audio.

Usage: place_round_product.py <video> <product_photo> <key_frame> <base_x> <base_y> <height_px> <out.mp4>
  key_frame: a frame index where the surface is clearly visible; base_x/base_y: where the product's base stands
  in that frame (on the surface's top); height_px: the product's real height in that frame, from a size reference
  (steps, doors, windows) - not a guess: a too-big product is what makes a composite look pasted.

Pipeline: cuts incl. jump cuts (person_mask.shots) -> track a patch of the surface around the base (object_compositor.track_anchor:
texture pattern + colour signature, verified every frame) -> bridge pans/occlusions inside each take with camera
motion -> occlusion (anything closer than the surface: occlusion.py) -> lathe sprite turned to the viewing ray ->
composite with contact shadow, exposure, tint, softness, grain.
"""
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from raul_gateway_8gb.object_compositor import (  # noqa: E402
    bridge_gaps, composite_object, homography_to_similarity, track_anchor)
from raul_gateway_8gb.person_mask import depth_maps, occluder_mask, person_masks, shots, surface_depth  # noqa: E402
from tools.lathe_turntable import LatheProduct  # noqa: E402


def main():
    video, photo_path = sys.argv[1], sys.argv[2]
    key, bx, by, height = int(sys.argv[3]), float(sys.argv[4]), float(sys.argv[5]), float(sys.argv[6])
    out_path = sys.argv[7]
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height,r_frame_rate", "-of", "csv=p=0", video],
                           capture_output=True, text=True, check=True).stdout.strip().split(",")
    W, H, fps = int(probe[0]), int(probe[1]), probe[2]
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    frames = [np.frombuffer(raw[i * W * H * 3:(i + 1) * W * H * 3], np.uint8).reshape(H, W, 3)
              for i in range(len(raw) // (W * H * 3))]
    del raw
    spans = shots(frames)  # also catches jump cuts inside a take (same place, new framing)
    cuts = [a for a, _ in spans] + [spans[-1][1]]
    print("takes:", list(zip(cuts, cuts[1:])))

    box = (int(bx - 90), int(by - 38), int(bx + 80), int(by + 52))  # surface patch around the base
    person = [m.astype(np.float16) for m in person_masks(frames)]
    hs = track_anchor(frames, key, box, person)
    hs = bridge_gaps(frames, hs, cuts, person)
    print(f"surface found in {sum(h is not None for h in hs)}/{len(frames)} frames")

    bases = [None if h is None else tuple(cv2.perspectiveTransform(np.float32([[[bx, by]]]), h)[0, 0]) for h in hs]
    sizes = [0 if h is None else height * float(np.sqrt(abs(np.linalg.det(homography_to_similarity(h, (bx, by))[:, :2]))))
             for h in hs]
    occluders = occlusion(frames, bases, sizes, person, cuts)
    del person

    # Yaw: the side facing the camera follows the viewing ray (pinhole, f ~ 1.07 x width for a phone).
    # shortcut: ignores camera translation along the surface; upgrade with a camera solve.
    prod = LatheProduct(cv2.cvtColor(cv2.imread(photo_path), cv2.COLOR_BGR2RGB))
    f_px = 1.07 * W
    sprites = []
    for b in bases:
        yaw = 0.0 if b is None else -(np.arctan((b[0] - W / 2) / f_px) - np.arctan((bx - W / 2) / f_px))
        sprites.append(Image.fromarray(prod.render(yaw, 0.3).astype(np.uint8), "RGBA") if b else Image.new("RGBA", (1, 1)))
    out = composite_object(frames, sprites, (bx, by), height,
                           [None if h is None else homography_to_similarity(h, (bx, by)) for h in hs], occluders)

    enc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                            "-r", fps, "-i", "-", "-i", video, "-map", "0:v", "-map", "1:a?", "-c:v", "libx264",
                            "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "copy", "-shortest", out_path],
                           stdin=subprocess.PIPE)
    for f in out:
        enc.stdin.write(f.tobytes())
    enc.stdin.close()
    enc.wait()
    np.save(out_path.replace(".mp4", "_hs.npy"), np.array([h if h is not None else np.full((3, 3), np.nan) for h in hs]))


def occlusion(frames, bases, sizes, person, cuts):
    """Per frame: what is in front of the product (people via matting, anything else via depth), or None.
    The surface's depth is remembered within a take while the base is clear, so an object that covers the whole
    base is not mistaken for the surface."""
    depth = depth_maps(frames)
    out = [None] * len(frames)
    for a, b in zip(cuts, cuts[1:]):
        remembered = None
        for i in range(a, b):
            if bases[i] is None:
                continue
            r = int(sizes[i] * 1.3) + 6
            cur = surface_depth(depth[i], person[i], bases[i], r)
            if cur is not None and (remembered is None or cur <= remembered * 1.25 + 0.05):
                remembered = cur  # base clear (or the camera moved closer): trust the measurement
            out[i] = occluder_mask(depth[i], person[i].astype(np.float32), bases[i], r,
                                   surface=remembered).astype(np.float16)
    return out


if __name__ == "__main__":
    main()
