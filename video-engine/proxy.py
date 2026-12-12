"""720p proxy for Gemma / Grounded-SAM 2 / CoTracker3 analysis and UI scrubbing.

Keeps the source frame rate and every frame (no drops/dupes), so proxy frame i == native frame i
and coordinates/timestamps found on the proxy map straight back to the 4K original.
"""
from slicer import FFMPEG, nvenc_available, run

PROXY_HEIGHT = 720


def make_proxy(src: str, out: str, height: int = PROXY_HEIGHT) -> str:
    enc = (["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23"] if nvenc_available("h264_nvenc")
           else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"])
    # Downscale to <=height without ever upscaling sub-720p sources; enforce even dims for yuv420p.
    vf = f"scale='trunc(iw*min(1,{height}/ih)/2)*2':'trunc(min(ih,{height})/2)*2':flags=bicubic"
    run([FFMPEG, "-y", "-v", "error", "-i", src, "-map", "0:v:0", "-map", "0:a?",
         "-vf", vf, "-fps_mode", "passthrough", *enc,
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out])
    return out
