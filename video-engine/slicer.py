"""Frame-exact slice extraction + splice-back for native-resolution (4K) video.

Everything goes through ffmpeg/ffprobe; frames cross into Python as raw bgr24 pipes with the
source's colour matrix stated explicitly, so composited slices don't shift colour.
"""
import json
import os
import shutil
import subprocess
from contextlib import contextmanager
from fractions import Fraction
from functools import cache
from pathlib import Path

import numpy as np


def _resolve_tool(env_key: str, name: str) -> str:
    if val := os.environ.get(env_key):
        return val
    if found := shutil.which(name):
        return found
    if os.name == "nt" and (local := os.environ.get("LOCALAPPDATA")):
        winget = Path(local) / "Microsoft" / "WinGet"
        for c in (winget / "Links" / f"{name}.exe",
                  *sorted((winget / "Packages").glob(f"Gyan.FFmpeg*/ffmpeg-*/bin/{name}.exe"))):
            if c.exists():
                return str(c)
    return name


FFMPEG = _resolve_tool("FFMPEG", "ffmpeg")
FFPROBE = _resolve_tool("FFPROBE", "ffprobe")

# ffprobe colour_space -> name accepted by the scale filter's *_color_matrix
_MATRIX = {"bt709": "bt709", "bt2020nc": "bt2020", "bt2020c": "bt2020", "bt470bg": "bt470",
           "smpte170m": "smpte170m", "smpte240m": "smpte240m", "fcc": "fcc"}
_CPU = {"h264": ["-c:v", "libx264", "-preset", "fast", "-crf", "16"],
        "hevc": ["-c:v", "libx265", "-preset", "fast", "-crf", "18", "-tag:v", "hvc1"]}
_GPU = {"h264": ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0"],
        "hevc": ["-c:v", "hevc_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0", "-tag:v", "hvc1"]}
_NVENC_PIX = {"h264": {"yuv420p", "nv12", "yuv444p"}, "hevc": {"yuv420p", "nv12", "yuv444p", "p010le"}}


def run(args: list[str]) -> str:
    p = subprocess.run(args, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f"{args[0]} failed ({p.returncode}):\n{p.stderr[-2000:]}")
    return p.stdout


def probe(path: str) -> dict:
    data = json.loads(run([FFPROBE, "-v", "error", "-print_format", "json",
                           "-show_streams", "-show_format", path]))
    v = next(s for s in data["streams"] if s["codec_type"] == "video")
    fps = Fraction(v["r_frame_rate"])
    duration = float(v.get("duration") or data["format"]["duration"])
    return {
        "width": v["width"], "height": v["height"], "fps": fps, "duration": duration,
        "nb_frames": int(v.get("nb_frames") or round(duration * fps)),
        "codec": v["codec_name"], "pix_fmt": v["pix_fmt"],
        "color_space": v.get("color_space"), "color_primaries": v.get("color_primaries"),
        "color_transfer": v.get("color_transfer"), "color_range": v.get("color_range"),
        "audio_codec": next((s["codec_name"] for s in data["streams"] if s["codec_type"] == "audio"), None),
    }


def _matrix(info: dict) -> tuple[str, str]:
    m = _MATRIX.get(info["color_space"] or "", "bt709" if info["height"] >= 720 else "smpte170m")
    return m, "pc" if info["color_range"] == "pc" else "tv"


@cache
def nvenc_available(encoder: str) -> bool:
    """One tiny test encode per process; False on machines without an NVIDIA GPU/driver."""
    if os.environ.get("SEAMLY_NVENC", "1") == "0":
        return False
    try:
        run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=s=256x256:d=0.1", "-c:v", encoder, "-f", "null", "-"])
        return True
    except RuntimeError:
        return False


def encode_args(info: dict) -> list[str]:
    """ffmpeg output args reproducing the source's codec, pixel format and colour tags.

    Uses NVENC when the GPU can encode that codec/pixel format, else libx264/libx265.
    """
    codec = info["codec"] if info["codec"] in _CPU else "h264"
    pix = "p010le" if (codec, info["pix_fmt"]) == ("hevc", "yuv420p10le") else info["pix_fmt"]  # NVENC's 10-bit layout
    gpu = pix in _NVENC_PIX[codec] and nvenc_available(_GPU[codec][1])
    args = (_GPU[codec] if gpu else _CPU[codec]) + ["-pix_fmt", pix if gpu else info["pix_fmt"]]
    for flag, key in (("-colorspace", "color_space"), ("-color_primaries", "color_primaries"),
                      ("-color_trc", "color_transfer"), ("-color_range", "color_range")):
        if info[key] and info[key] != "unknown":
            args += [flag, info[key]]
    return args


def frame_range(info: dict, start_sec: float, end_sec: float) -> tuple[int, int]:
    s, e = round(start_sec * info["fps"]), round(end_sec * info["fps"])
    if not 0 <= s < e <= info["nb_frames"]:
        raise ValueError(f"slice {start_sec}-{end_sec}s outside video (0-{info['duration']:.2f}s)")
    return s, e


def extract_slice(src: str, start_sec: float, end_sec: float, out: str) -> str:
    """Frame-exact video-only slice at native resolution (audio stays in the original)."""
    info = probe(src)
    s, e = frame_range(info, start_sec, end_sec)
    # trim by frame index (not -ss) so extract and splice agree on the exact same frames
    run([FFMPEG, "-y", "-v", "error", "-i", src, "-map", "0:v:0", "-an",
         "-vf", f"trim=start_frame={s}:end_frame={e},setpts=PTS-STARTPTS",
         *encode_args(info), out])
    return out


def read_frames(path: str, info: dict, input_args: list[str] = (), vf: str | None = None):
    """Yield HxWx3 uint8 BGR frames, decoded with the source's colour matrix.

    input_args/vf: e.g. read a PNG sequence through a filter chain (vf must output info's size).
    """
    w, h = info["width"], info["height"]
    m, r = _matrix(info)
    p = subprocess.Popen([FFMPEG, "-v", "error", *input_args, "-i", path, "-vf",
                          vf or f"scale=in_color_matrix={m}:in_range={r}", "-f", "rawvideo",
                          "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    size = w * h * 3
    try:
        while len(buf := p.stdout.read(size)) == size:
            yield np.frombuffer(buf, np.uint8).reshape(h, w, 3)
    except GeneratorExit:  # consumer stopped early: not an error
        p.kill()
        p.wait()
        raise
    finally:
        p.stdout.close()
        err = p.stderr.read()  # shortcut: read after stdout; fine with -v error (tiny stderr)
        p.stderr.close()
    if p.wait():
        raise RuntimeError(f"ffmpeg decode failed:\n{err.decode()[-2000:]}")


@contextmanager
def frame_writer(out: str, info: dict, extra: list[str] | None = None):
    """Yields write(frame) that encodes BGR frames to `out` matching `info`'s codec/colour."""
    m, r = _matrix(info)
    p = subprocess.Popen([FFMPEG, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
                          "-s", f"{info['width']}x{info['height']}", "-r", str(info["fps"]), "-i", "-",
                          "-vf", f"scale=out_color_matrix={m}:out_range={r}",
                          *(extra or encode_args(info)), out],
                         stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        yield lambda f: p.stdin.write(np.ascontiguousarray(f).tobytes())
    finally:
        p.stdin.close()
        err = p.stderr.read()
        if p.wait():
            raise RuntimeError(f"ffmpeg encode failed:\n{err.decode()[-2000:]}")


def splice(src: str, edited: str, start_sec: float, end_sec: float, out: str) -> str:
    """Replace frames [start,end) of src with `edited`; audio is stream-copied untouched.

    shortcut: re-encodes the whole video stream (one pass, matched codec/colour) instead of a
    keyframe-aware smart cut; fine for <=40s clips, upgrade if render time matters.
    """
    info = probe(src)
    s, e = frame_range(info, start_sec, end_sec)
    if probe(edited)["nb_frames"] != e - s:
        raise ValueError(f"edited slice has {probe(edited)['nb_frames']} frames, expected {e - s}")
    parts, chains = [], []
    if s > 0:
        chains.append(f"[0:v]trim=end_frame={s},setpts=PTS-STARTPTS,setsar=1[a]"); parts.append("[a]")
    chains.append("[1:v]setpts=PTS-STARTPTS,setsar=1[b]"); parts.append("[b]")
    if e < info["nb_frames"]:
        chains.append(f"[0:v]trim=start_frame={e},setpts=PTS-STARTPTS,setsar=1[c]"); parts.append("[c]")
    graph = ";".join(chains) + f";{''.join(parts)}concat=n={len(parts)}:v=1:a=0[v]"
    run([FFMPEG, "-y", "-v", "error", "-i", src, "-i", edited, "-filter_complex", graph,
         "-map", "[v]", "-map", "0:a?", "-c:a", "copy", "-r", str(info["fps"]),
         *encode_args(info), "-map_metadata", "0", "-movflags", "+faststart", out])
    return out
