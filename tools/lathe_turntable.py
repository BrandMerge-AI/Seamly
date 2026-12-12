"""Turn a photo of a round product (bottle, can) into a 3D lathe model and render it turning.

Usage: lathe_turntable.py <photo> <out.mp4> [seconds=5] [sway_deg=60, 0 = full turn]

The product is a body of revolution: its outline per row (found from edges, checked on both sides) is spun
around the vertical axis and the photo is wrapped on as texture, so the logo stays pixel-exact.
shortcut: the back shows the front print again (one photo); upgrade with a second photo of the back.
"""
import subprocess, sys
import cv2
import numpy as np

photo = cv2.cvtColor(cv2.imread(sys.argv[1]), cv2.COLOR_BGR2RGB).astype(np.float32)
secs = float(sys.argv[3]) if len(sys.argv) > 3 else 5.0
sway = np.radians(float(sys.argv[4])) if len(sys.argv) > 4 else np.radians(60)
ph, pw = photo.shape[:2]

# Axis from the opaque part (GrabCut), outline from edges: clear glass looks like the backdrop to GrabCut.
bgr = cv2.cvtColor(photo.astype(np.uint8), cv2.COLOR_RGB2BGR)
gc = np.zeros((ph, pw), np.uint8)
cv2.grabCut(bgr, gc, (pw // 5, 15, pw - 2 * (pw // 5), ph - 25), np.zeros((1, 65)), np.zeros((1, 65)), 8, cv2.GC_INIT_WITH_RECT)
solid = np.isin(gc, (1, 3))
cx = float(np.median([(np.flatnonzero(row).min() + np.flatnonzero(row).max()) / 2 for row in solid if row.any()]))
gx = np.abs(cv2.Sobel(cv2.GaussianBlur(photo.mean(2), (0, 0), 1.0), cv2.CV_32F, 1, 0, ksize=3))
r = np.zeros(ph, np.float32)
half = int(min(cx, pw - cx)) - 2
for y in range(ph):
    row = gx[y, int(cx) - half:int(cx) + half]
    xs = np.flatnonzero(row > max(12.0, 0.25 * row.max())) + int(cx) - half
    xs = xs[np.abs(xs - cx) > 3]
    if xs.size:
        r[y] = min(cx - xs.min(), xs.max() - cx)  # both sides must agree: backdrop clutter is one-sided
rows = np.flatnonzero(r > 0)
y0, y1 = rows.min(), rows.max()
r = cv2.GaussianBlur(cv2.medianBlur(np.clip(r, 0, 255).astype(np.uint8)[:, None], 7).astype(np.float32), (1, 0), 1.2)[:, 0]
r[:y0] = 0
r[y1 + 1:] = 0

# Lighting is baked into the photo. For a cylinder it depends on the angle to the camera, not on the label:
# estimate it per angle (row-normalised median), divide it out, and re-apply it at the screen angle each frame.
PY, PX = np.mgrid[0:ph, 0:pw].astype(np.float32)
rp = r[:, None] * np.ones((1, pw), np.float32)
inp = (np.abs(PX - cx) < rp - 1) & (rp > 20)
thp = np.arcsin(np.clip((PX - cx) / np.maximum(rp, 1e-3), -1, 1))
lum = photo.mean(2)
rel = lum / np.maximum(np.array([np.median(lum[y][inp[y]]) if inp[y].any() else 1 for y in range(ph)])[:, None], 1)
bins = np.linspace(-np.pi / 2, np.pi / 2, 49)
idx = np.clip(np.digitize(thp, bins) - 1, 0, 47)
shade = np.array([np.median(rel[inp & (idx == b)]) if (inp & (idx == b)).sum() > 50 else np.nan for b in range(48)])
centers = (bins[:-1] + bins[1:]) / 2
ok = ~np.isnan(shade)
shade = np.convolve(np.interp(centers, centers[ok], shade[ok]), np.ones(3) / 3, mode="same")
shade = np.clip(shade / np.interp(0, centers, shade), 0.35, 2.5)
S_of = lambda th: np.interp(th, centers, shade).astype(np.float32)[..., None]
albedo = np.where(inp[..., None], photo / S_of(thp), photo)

W, H, S, FPS = 720, 1280, 2.0, 30
ox, oy = W / 2, (H - (y1 - y0) * S) / 2 - y0 * S  # screen position of photo (0,0) axis-relative
X, Y = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
py = (Y - oy) / S
rr = np.interp(py, np.arange(ph), r, left=0, right=0)
xd = (X - ox) / S
inside = np.abs(xd) < rr
theta = np.arcsin(np.clip(xd / np.maximum(rr, 1e-3), -1, 1))
alpha = np.clip(rr * S - np.abs(xd * S) + 0.5, 0, 1)[..., None]

# Studio backdrop like the photo: vertical grey gradient + soft contact shadow under the base.
top, bottom = photo[5, 5], photo[ph - 5, 5]
t = (Y / H)[..., None]
bg = top * (1 - t) + bottom * t
shadow = np.zeros((H, W), np.float32)
base_y = int(oy + y1 * S)
cv2.ellipse(shadow, (int(ox), base_y), (int(r[y1 - 5] * S * 1.15), int(r[y1 - 5] * S * 0.18)), 0, 0, 360, 1.0, -1)
bg *= 1 - cv2.GaussianBlur(shadow, (0, 0), 14)[..., None] * 0.45

k = 0.081  # angle remap: photo columns near the silhouette are foreshortened/dark, sample at most +-72 deg
enc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                        "-i", "-", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", sys.argv[2]], stdin=subprocess.PIPE)
n = int(secs * FPS)
for i in range(n):
    phi = sway * np.sin(2 * np.pi * i / n) if sway else 2 * np.pi * i / n
    a = (theta + phi + np.pi) % (2 * np.pi) - np.pi
    # Front print covers |a| < 90 deg, back print the rest; cross-fade over 70-110 deg so no seam shows.
    a_back = (a + 2 * np.pi) % (2 * np.pi) - np.pi
    w = np.clip((np.abs(a) - np.radians(70)) / np.radians(40), 0, 1)[..., None]
    w = w * w * (3 - 2 * w)
    a_front = np.clip(a, -np.radians(110), np.radians(110))
    texs = []
    for aa in (a_front, a_back):
        aa = aa - k * aa ** 3
        texs.append(cv2.remap(albedo, (cx + rr * np.sin(aa)).astype(np.float32), py.astype(np.float32), cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE))
    tex = (texs[0] * (1 - w) + texs[1] * w) * S_of(theta)
    frame = np.where(inside[..., None], tex * alpha + bg * (1 - alpha), bg)
    enc.stdin.write(np.clip(frame, 0, 255).astype(np.uint8).tobytes())
    if i in (0, n // 8, n // 4, n // 2, 3 * n // 4):
        cv2.imwrite(sys.argv[2].replace(".mp4", f"_{i}.jpg"), cv2.cvtColor(np.clip(frame, 0, 255).astype(np.uint8), cv2.COLOR_RGB2BGR))
enc.stdin.close()
enc.wait()
print("frames", n)
