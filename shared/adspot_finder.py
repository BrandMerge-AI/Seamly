#!/usr/bin/env python3
"""
Dynamic Brand Placement & Iterative 30s Multi-Chunk Video Analyzer
(LM Studio Gemma 4 26B -> Wan 2.1 VACE / FLF2V / I2V)
==================================================================

Analyzes both short videos (e.g. 10s Shorts/Reels) and long videos (e.g. 10m-3h+
YouTube videos, podcasts, streams) using your local Gemma 26B model on LM Studio
to find the best continuous scene matching ANY custom brand request (e.g. "put a
soda can on a desk", "put a brand logo on the speaker's shirt", "place a neon
sign on the background wall").

Key Capabilities:
1. Overcomes LM Studio's Lack of Direct Video Support:
   - Single-pass FFmpeg + NumPy audio FFT (loudness dBFS, 300-3400 Hz speech
     activity, silence pauses) + downscaled `scdet` shot-boundary detection +
     zero-temp-file RGB frame stream (motion stability, lighting, sharpness,
     color palette) + annotated 4x3 timestamped Storyboard Contact Sheets.
   - Automatic LM Studio vision routing: zero-VRAM-swap Rich Scene Telemetry
     (default for text-only GGUFs), Direct Vision (`type == "vlm"`), or Hybrid
     VLM Captioner (`--vision-helper auto`, e.g. `qwen/qwen3-vl-8b`).

2. Continuous Scene Matching + Iterative >30s Chunking (`30s + 30s + ...`):
   - Segments the video into continuous camera shots/scenes and finds the best
     span `[adspot_start, adspot_end]` for the brand's custom placement —
     supporting spans shorter than 30s, exactly 30s, or longer than 30s (e.g.
     60s, 75s, 120s+ via `--adspot-duration auto` or `--adspot-duration 75`).
   - Slices the entire ad-spot span iteratively into chained 30-second chunks
     (`chunks/chunk_001`, `chunk_002`, `chunk_003`, ...) until the full ad-spot
     is covered!
   - Exports per-chunk Wan 2.1 VACE assets:
     * `source_chunk.mp4` (30s control video slice)
     * `first_frame_wan21.png` & `last_frame_wan21.png` (mod-16 Wan 2.1 frames)
     * `vace_mask_wan21.png` (feathered binary inpainting mask at predicted bbox)
     * `placement_preview.jpg` (visual preview of target box + brand request)
     * `vace_chunk_job.json` (chained reference spec so Chunk N+1 locks onto
       Chunk N's last generated frame for seamless multi-chunk consistency)

3. Audio-Preserving Multi-Chunk Re-Stitcher (`--replace-chunks`):
   - Splices all Wan 2.1 VACE edited 30s chunks back into the full host video
     while preserving 100% of the original dialogue/lip-sync audio track!
   - Also retains `--stitch-ad` if inserting a cut-away commercial clip.
"""

from __future__ import annotations

import argparse
import base64
import dataclasses
from dataclasses import dataclass, field
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
import requests


# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------

@dataclass
class VideoMetadata:
    path: str
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool
    has_subtitles: bool
    video_codec: str
    audio_codec: Optional[str]


@dataclass
class SilenceSpan:
    start: float
    end: float
    duration: float

    @property
    def midpoint(self) -> float:
        return 0.5 * (self.start + self.end)


@dataclass
class SceneCut:
    timestamp: float
    score: float


@dataclass
class SubtitleCue:
    start: float
    end: float
    text: str


@dataclass
class AudioBin:
    timestamp: float
    rms_db: float
    speech_ratio: float
    is_silent: bool


@dataclass
class VisualSample:
    timestamp: float
    luma: float
    contrast: float
    saturation: float
    motion: float
    sharpness: float
    dominant_hex: str
    is_black_fade: bool
    thumb_rgb: Optional[np.ndarray] = field(default=None, repr=False)


@dataclass
class ContinuousScene:
    scene_id: int
    start_sec: float
    end_sec: float
    duration_sec: float
    avg_motion: float
    motion_stability: str  # "very_stable_tripod", "steady_presenter", "moderate_movement", "high_action"
    avg_sharpness: float
    avg_luma: float
    speech_activity: float
    dominant_hex: str
    suitability_score: float
    dialogue_excerpt: str = ""
    visual_caption: str = ""


@dataclass
class CandidateSpot:
    id: int
    timestamp: float
    source: str
    heuristic_score: float
    cut_score: float
    pause_duration: float
    energy_drop_db: float
    speech_before: float
    speech_after: float
    motion_before: float
    motion_after: float
    sharpness: float
    is_fade: bool
    dominant_hex_before: str
    dominant_hex_after: str
    subtitle_context: str = ""


# ---------------------------------------------------------------------------
# Formatting & Geometry Helpers
# ---------------------------------------------------------------------------

def fmt_ts(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = seconds % 60.0
    if hrs > 0:
        return f"{hrs:02d}:{mins:02d}:{secs:05.2f}"
    return f"{mins:02d}:{secs:05.2f}"


def fmt_ts_ffmpeg(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = seconds % 60.0
    return f"{hrs:02d}:{mins:02d}:{secs:06.3f}"


def compute_wan21_resolution(width: int, height: int, tier: str = "720p") -> Tuple[int, int]:
    """Select mod-16 Wan 2.1 native bucket matching source aspect ratio."""
    aspect = width / max(1, height)
    target_pixels = (832 * 480) if tier == "480p" else (1280 * 720)

    if 1.65 <= aspect <= 1.85:
        return (832, 480) if tier == "480p" else (1280, 720)
    if 0.52 <= aspect <= 0.60:
        return (480, 832) if tier == "480p" else (720, 1280)
    if 0.92 <= aspect <= 1.08:
        return (640, 640) if tier == "480p" else (960, 960)

    h = math.sqrt(target_pixels / aspect)
    w = h * aspect
    w16 = max(256, int(round(w / 16.0)) * 16)
    h16 = max(256, int(round(h / 16.0)) * 16)
    return (w16, h16)


def sanitize_bbox(raw_bbox: Any) -> List[float]:
    """Clamp normalized [x1, y1, x2, y2] placement box inside [0.04, 0.96]."""
    default = [0.62, 0.58, 0.84, 0.88]
    if not isinstance(raw_bbox, (list, tuple)) or len(raw_bbox) != 4:
        return default
    try:
        x1, y1, x2, y2 = [float(v) for v in raw_bbox]
    except Exception:
        return default
    # Handle 0..100 or 0..1000 scale if model ever emitted percentages
    if max(abs(x1), abs(y1), abs(x2), abs(y2)) > 1.5:
        scale = 1000.0 if max(x2, y2) > 100.0 else 100.0
        x1, y1, x2, y2 = x1 / scale, y1 / scale, x2 / scale, y2 / scale

    x1, x2 = min(x1, x2), max(x1, x2)
    y1, y2 = min(y1, y2), max(y1, y2)
    x1 = max(0.03, min(0.90, x1))
    y1 = max(0.03, min(0.90, y1))
    x2 = max(x1 + 0.08, min(0.97, x2))
    y2 = max(y1 + 0.08, min(0.97, y2))
    return [round(x1, 3), round(y1, 3), round(x2, 3), round(y2, 3)]


def slice_span_into_iterative_chunks(
    span_start: float,
    span_end: float,
    chunk_size: float = 30.0,
    min_tail_sec: float = 1.2,
) -> List[Tuple[float, float]]:
    """
    Slice any ad-spot span [span_start, span_end] (whether 12s, 30s, 75s, or 180s)
    into sequential 30s chunks (`30s + 30s + ... + remainder`) until finished.
    Tiny sub-second floating-point tails (< min_tail_sec) are merged cleanly.
    """
    span_start = round(max(0.0, span_start), 3)
    span_end = round(max(span_start + 0.2, span_end), 3)
    chunk_size = max(2.0, float(chunk_size))

    chunks: List[Tuple[float, float]] = []
    cursor = span_start
    while cursor < span_end - 1e-4:
        nxt = min(span_end, cursor + chunk_size)
        remaining_after = span_end - nxt
        if 0.0 < remaining_after < min_tail_sec:
            nxt = span_end
        chunks.append((round(cursor, 3), round(nxt, 3)))
        cursor = nxt
    return chunks


def resolve_adspot_span(
    gemma_start: float,
    gemma_end: float,
    video_duration: float,
    adspot_duration_arg: str,
    chunk_size: float,
    max_auto_duration: float,
    scenes: List[ContinuousScene],
) -> Tuple[float, float, str]:
    """
    Resolve the exact [adspot_start, adspot_end] span:
      - If `--adspot-duration <seconds>` (e.g. 30, 60, 75, 120) was explicitly requested:
        anchors at Gemma's chosen start (clamped to `[0, video_duration]`) for that exact length.
      - If `--adspot-duration auto`:
        uses Gemma's chosen continuous scene span `[gemma_start, gemma_end]` (up to `max_auto_duration`),
        supporting multi-chunk >30s scenes automatically!
    """
    dur = video_duration
    gemma_start = max(0.0, min(dur - 0.5, float(gemma_start)))
    gemma_end = max(gemma_start + 0.5, min(dur, float(gemma_end)))

    arg_clean = str(adspot_duration_arg).strip().lower()
    if arg_clean != "auto":
        req_len = float(arg_clean)
        if dur <= req_len:
            return (0.0, round(dur, 3), f"full_short_video ({dur:.1f}s <= requested {req_len:.1f}s)")
        start = max(0.0, min(dur - req_len, gemma_start))
        end = min(dur, start + req_len)
        return (round(start, 3), round(end, 3), f"fixed_requested_duration ({req_len:.1f}s)")

    # "auto" mode: match the natural continuous scene span (can be <30s, 30s, or >30s!)
    span_len = gemma_end - gemma_start
    if span_len < min(8.0, dur):
        # Expand to matching continuous scene or default chunk_size
        containing = next(
            (s for s in scenes if s.start_sec - 0.5 <= gemma_start <= s.end_sec + 0.5),
            None,
        )
        if containing and containing.duration_sec >= 5.0:
            gemma_start = containing.start_sec
            gemma_end = min(containing.end_sec, gemma_start + max_auto_duration)
        else:
            target = min(dur, chunk_size)
            gemma_start = max(0.0, min(dur - target, gemma_start))
            gemma_end = min(dur, gemma_start + target)

    if (gemma_end - gemma_start) > max_auto_duration:
        gemma_end = gemma_start + max_auto_duration

    return (
        round(gemma_start, 3),
        round(min(dur, gemma_end), 3),
        f"auto_scene_matched ({gemma_end - gemma_start:.1f}s across continuous scene)",
    )


# ---------------------------------------------------------------------------
# FFmpeg / FFprobe Video Deconstruction
# ---------------------------------------------------------------------------

def ensure_ffmpeg() -> Tuple[str, str]:
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")
    if not ffmpeg_bin or not ffprobe_bin:
        raise RuntimeError(
            "ffmpeg and ffprobe must be installed and on PATH. "
            "Install via `winget install Gyan.FFmpeg`."
        )
    return ffmpeg_bin, ffprobe_bin


def probe_video(video_path: Path, ffprobe_bin: str) -> VideoMetadata:
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]
    res = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True
    )
    info = json.loads(res.stdout)
    streams = info.get("streams", [])
    fmt = info.get("format", {})

    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not v_stream:
        raise ValueError(f"No video stream found in {video_path}")

    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    s_stream = next((s for s in streams if s.get("codec_type") == "subtitle"), None)

    duration = float(fmt.get("duration") or v_stream.get("duration") or 0.0)
    if duration <= 0:
        raise ValueError(f"Could not determine positive duration for {video_path}")

    width = int(v_stream.get("width", 1280))
    height = int(v_stream.get("height", 720))

    fps_str = v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate") or "30/1"
    if "/" in fps_str:
        num, den = fps_str.split("/", 1)
        fps = float(num) / max(1.0, float(den))
    else:
        fps = float(fps_str or 30.0)
    if fps <= 0 or fps > 240:
        fps = 30.0

    return VideoMetadata(
        path=str(video_path.resolve()),
        duration=duration,
        width=width,
        height=height,
        fps=round(fps, 3),
        has_audio=a_stream is not None,
        has_subtitles=s_stream is not None,
        video_codec=v_stream.get("codec_name", "unknown"),
        audio_codec=a_stream.get("codec_name") if a_stream else None,
    )


def analyze_audio_timeline(
    video_path: Path,
    meta: VideoMetadata,
    ffmpeg_bin: str,
    bin_sec: float = 0.5,
) -> Tuple[List[AudioBin], List[SilenceSpan]]:
    if not meta.has_audio:
        return [], []

    sample_rate = 8000
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-i", str(video_path),
        "-vn",
        "-af", "silencedetect=noise=-32dB:d=0.30",
        "-ac", "1",
        "-ar", str(sample_rate),
        "-f", "s16le",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True)
    pcm_bytes = proc.stdout
    stderr_text = proc.stderr.decode("utf-8", errors="replace")

    silences: List[SilenceSpan] = []
    cur_start: Optional[float] = None
    re_start = re.compile(r"silence_start:\s*([0-9.]+)")
    re_end = re.compile(r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)")

    for line in stderr_text.splitlines():
        m_s = re_start.search(line)
        if m_s:
            cur_start = float(m_s.group(1))
            continue
        m_e = re_end.search(line)
        if m_e:
            end_val = float(m_e.group(1))
            dur_val = float(m_e.group(2))
            start_val = cur_start if cur_start is not None else max(0.0, end_val - dur_val)
            silences.append(SilenceSpan(start=start_val, end=end_val, duration=dur_val))
            cur_start = None

    if cur_start is not None and meta.duration > cur_start:
        silences.append(
            SilenceSpan(start=cur_start, end=meta.duration, duration=meta.duration - cur_start)
        )

    if not pcm_bytes:
        return [], silences

    samples = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    win_len = max(1, int(sample_rate * bin_sec))
    num_bins = len(samples) // win_len
    if num_bins == 0:
        return [], silences

    trimmed = samples[: num_bins * win_len].reshape(num_bins, win_len)
    rms = np.sqrt(np.mean(trimmed * trimmed, axis=1) + 1e-12)
    rms_db = 20.0 * np.log10(np.maximum(rms, 1e-5))

    window = np.hanning(win_len).astype(np.float32)
    spec = np.abs(np.fft.rfft(trimmed * window, axis=1)) ** 2
    freqs = np.fft.rfftfreq(win_len, d=1.0 / sample_rate)
    voice_mask = (freqs >= 300.0) & (freqs <= 3400.0)
    ac_mask = freqs >= 60.0

    voice_energy = np.sum(spec[:, voice_mask], axis=1)
    total_energy = np.sum(spec[:, ac_mask], axis=1) + 1e-12
    raw_voice_ratio = voice_energy / total_energy

    loudness_weight = np.clip((rms_db + 42.0) / 22.0, 0.0, 1.0)
    speech_score = np.clip(raw_voice_ratio * loudness_weight, 0.0, 1.0)

    bins: List[AudioBin] = []
    for i in range(num_bins):
        t = round((i + 0.5) * bin_sec, 3)
        is_sil = bool(rms_db[i] < -35.0) or any(s.start <= t <= s.end for s in silences)
        bins.append(
            AudioBin(
                timestamp=t,
                rms_db=round(float(rms_db[i]), 2),
                speech_ratio=round(float(speech_score[i]), 3),
                is_silent=is_sil,
            )
        )

    return bins, silences


def detect_scene_cuts(
    video_path: Path,
    ffmpeg_bin: str,
    threshold: float = 8.0,
) -> List[SceneCut]:
    cmd = [
        ffmpeg_bin, "-hide_banner",
        "-i", str(video_path),
        "-vf", f"scale=320:-2,scdet=threshold={threshold:.1f}",
        "-an",
        "-f", "null",
        os.devnull,
    ]
    res = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    re_scd = re.compile(r"lavfi\.scd\.score:\s*([0-9.]+).*?lavfi\.scd\.time:\s*([0-9.]+)")
    cuts: List[SceneCut] = []
    for line in res.stderr.splitlines():
        m = re_scd.search(line)
        if m:
            score = float(m.group(1))
            ts = round(float(m.group(2)), 3)
            if not cuts or abs(ts - cuts[-1].timestamp) > 0.25:
                cuts.append(SceneCut(timestamp=ts, score=round(score, 2)))
            elif score > cuts[-1].score:
                cuts[-1] = SceneCut(timestamp=ts, score=round(score, 2))
    return cuts


def parse_srt_or_vtt(raw_text: str) -> List[SubtitleCue]:
    cues: List[SubtitleCue] = []
    re_time = re.compile(
        r"(?:(\d+):)?(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(?:(\d+):)?(\d{2}):(\d{2})[,.](\d{3})"
    )
    blocks = re.split(r"\r?\n\r?\n", raw_text.strip())
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        time_idx = -1
        m_found = None
        for idx, ln in enumerate(lines):
            m = re_time.search(ln)
            if m:
                time_idx = idx
                m_found = m
                break
        if m_found is None:
            continue
        g = m_found.groups()
        h1 = int(g[0] or 0)
        s1 = h1 * 3600 + int(g[1]) * 60 + int(g[2]) + int(g[3]) / 1000.0
        h2 = int(g[4] or 0)
        s2 = h2 * 3600 + int(g[5]) * 60 + int(g[6]) + int(g[7]) / 1000.0
        txt = " ".join(lines[time_idx + 1 :])
        txt = re.sub(r"<[^>]+>", "", txt).strip()
        if txt:
            cues.append(SubtitleCue(start=round(s1, 2), end=round(s2, 2), text=txt))
    return cues


def extract_subtitles(video_path: Path, meta: VideoMetadata, ffmpeg_bin: str) -> List[SubtitleCue]:
    for ext in (".srt", ".vtt", ".en.srt", ".en.vtt"):
        candidate = video_path.with_suffix(ext)
        if candidate.exists():
            return parse_srt_or_vtt(candidate.read_text(encoding="utf-8", errors="replace"))

    if not meta.has_subtitles:
        return []

    cmd = [
        ffmpeg_bin, "-hide_banner", "-v", "error",
        "-i", str(video_path),
        "-map", "0:s:0",
        "-f", "srt",
        "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode == 0 and res.stdout.strip():
        return parse_srt_or_vtt(res.stdout)
    return []


def choose_sample_interval(duration: float) -> float:
    if duration <= 45.0:
        return 0.5
    if duration <= 180.0:
        return 1.0
    if duration <= 900.0:
        return 2.0
    if duration <= 3600.0:
        return round(max(3.0, duration / 450.0), 2)
    return round(duration / 550.0, 2)


def sample_visual_timeline(
    video_path: Path,
    ffmpeg_bin: str,
    interval_sec: float,
    start_sec: float = 0.0,
    duration_sec: Optional[float] = None,
    thumb_w: int = 320,
    thumb_h: int = 180,
    keep_thumbs: bool = True,
) -> List[VisualSample]:
    fps_expr = f"1/{interval_sec:.4f}"
    vf = (
        f"fps={fps_expr},"
        f"scale={thumb_w}:{thumb_h}:force_original_aspect_ratio=decrease,"
        f"pad={thumb_w}:{thumb_h}:(ow-iw)/2:(oh-ih)/2"
    )
    cmd = [ffmpeg_bin, "-hide_banner", "-v", "error"]
    if start_sec > 0:
        cmd += ["-ss", f"{start_sec:.3f}"]
    cmd += ["-i", str(video_path)]
    if duration_sec is not None and duration_sec > 0:
        cmd += ["-t", f"{duration_sec:.3f}"]
    cmd += ["-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]

    frame_bytes = thumb_w * thumb_h * 3
    samples: List[VisualSample] = []
    prev_gray: Optional[np.ndarray] = None

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    assert proc.stdout is not None
    idx = 0
    try:
        while True:
            buf = proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            arr = np.frombuffer(buf, dtype=np.uint8).reshape((thumb_h, thumb_w, 3))
            arr_f = arr.astype(np.float32)

            gray = 0.299 * arr_f[:, :, 0] + 0.587 * arr_f[:, :, 1] + 0.114 * arr_f[:, :, 2]
            luma = float(np.mean(gray))
            contrast = float(np.std(gray))
            sat = float(np.mean(np.max(arr_f, axis=2) - np.min(arr_f, axis=2)))

            if prev_gray is None:
                motion = 0.0
            else:
                motion = float(np.mean(np.abs(gray - prev_gray)) / 255.0 * 100.0)
            prev_gray = gray

            gx = np.abs(gray[:, 1:] - gray[:, :-1])
            gy = np.abs(gray[1:, :] - gray[:-1, :])
            sharpness = float(0.5 * (np.mean(gx) + np.mean(gy)))

            cy0, cy1 = thumb_h // 5, (4 * thumb_h) // 5
            cx0, cx1 = thumb_w // 5, (4 * thumb_w) // 5
            mean_rgb = np.mean(arr_f[cy0:cy1, cx0:cx1, :], axis=(0, 1))
            dom_hex = "#{:02X}{:02X}{:02X}".format(
                int(np.clip(mean_rgb[0], 0, 255)),
                int(np.clip(mean_rgb[1], 0, 255)),
                int(np.clip(mean_rgb[2], 0, 255)),
            )

            ts = round(start_sec + (idx + 0.5) * interval_sec, 3)
            samples.append(
                VisualSample(
                    timestamp=ts,
                    luma=round(luma, 1),
                    contrast=round(contrast, 1),
                    saturation=round(sat, 1),
                    motion=round(motion, 2),
                    sharpness=round(sharpness, 2),
                    dominant_hex=dom_hex,
                    is_black_fade=bool(luma < 18.0 and contrast < 14.0),
                    thumb_rgb=arr.copy() if keep_thumbs else None,
                )
            )
            idx += 1
    finally:
        proc.stdout.close()
        proc.wait()

    return samples


# ---------------------------------------------------------------------------
# Continuous Scene Builder & Candidate Spot Synthesis
# ---------------------------------------------------------------------------

def build_continuous_scenes(
    meta: VideoMetadata,
    cuts: List[SceneCut],
    visual_samples: List[VisualSample],
    audio_bins: List[AudioBin],
    subtitles: List[SubtitleCue],
) -> List[ContinuousScene]:
    """
    Partition the video into continuous camera shots/scenes (crucial for in-scene
    product placement like keeping a soda can on a desk or a logo on a shirt
    across a 30s, 60s, or 90s+ continuous scene!).
    """
    dur = meta.duration
    major_cuts = sorted(
        c.timestamp for c in cuts
        if c.score >= 10.0 and 0.8 <= c.timestamp <= (dur - 0.8)
    )
    boundaries = [0.0]
    for ct in major_cuts:
        if ct - boundaries[-1] >= 2.0:
            boundaries.append(ct)
    if dur - boundaries[-1] >= 1.0:
        boundaries.append(round(dur, 3))
    else:
        boundaries[-1] = round(dur, 3)

    # If a single continuous uncut video is > 120s (e.g. a 30-min podcast),
    # create 60s logical scene windows while noting there are zero camera cuts.
    if len(boundaries) == 2 and dur > 120.0:
        win = 60.0
        boundaries = [round(float(x), 3) for x in np.arange(0.0, dur, win)]
        if boundaries[-1] < dur:
            boundaries.append(round(dur, 3))

    scenes: List[ContinuousScene] = []
    for idx in range(len(boundaries) - 1):
        t0 = boundaries[idx]
        t1 = boundaries[idx + 1]
        s_dur = round(t1 - t0, 3)
        v_in = [v for v in visual_samples if t0 <= v.timestamp <= t1]
        a_in = [a for a in audio_bins if t0 <= a.timestamp <= t1]
        sub_in = [s for s in subtitles if t0 <= s.start <= t1]

        # Exclude cut-boundary motion spike (first sample of scene)
        inner_v = v_in[1:] if len(v_in) > 2 else v_in
        avg_mot = round(float(np.mean([v.motion for v in inner_v])), 2) if inner_v else 0.0
        avg_sharp = round(float(np.mean([v.sharpness for v in v_in])), 2) if v_in else 8.0
        avg_luma = round(float(np.mean([v.luma for v in v_in])), 1) if v_in else 120.0
        speech_act = round(float(np.mean([a.speech_ratio for a in a_in])), 2) if a_in else 0.0
        dom_hex = v_in[len(v_in) // 2].dominant_hex if v_in else "#808080"

        if avg_mot < 1.8:
            stab = "very_stable_tripod"
        elif avg_mot < 6.5:
            stab = "steady_presenter"
        elif avg_mot < 16.0:
            stab = "moderate_movement"
        else:
            stab = "high_action"

        # Suitability for in-scene object/apparel placement (Wan 2.1 VACE loves
        # steady camera framing, good lighting, crisp edges, and sustained duration!)
        dur_bonus = min(30.0, s_dur * 0.65)
        stab_bonus = 26.0 if avg_mot < 2.5 else (18.0 if avg_mot < 7.0 else (6.0 if avg_mot < 16.0 else -10.0))
        luma_bonus = 12.0 if 38.0 <= avg_luma <= 225.0 else -8.0
        sharp_bonus = min(14.0, avg_sharp * 1.1)
        speech_bonus = min(10.0, speech_act * 18.0)
        suit_score = round(float(np.clip(15.0 + dur_bonus + stab_bonus + luma_bonus + sharp_bonus + speech_bonus, 1.0, 99.0)), 1)

        scenes.append(
            ContinuousScene(
                scene_id=idx + 1,
                start_sec=round(t0, 3),
                end_sec=round(t1, 3),
                duration_sec=s_dur,
                avg_motion=avg_mot,
                motion_stability=stab,
                avg_sharpness=avg_sharp,
                avg_luma=avg_luma,
                speech_activity=speech_act,
                dominant_hex=dom_hex,
                suitability_score=suit_score,
                dialogue_excerpt=" / ".join(s.text for s in sub_in[:3])[:160] if sub_in else "",
            )
        )
    return scenes


def build_candidate_spots(
    meta: VideoMetadata,
    cuts: List[SceneCut],
    silences: List[SilenceSpan],
    audio_bins: List[AudioBin],
    visual_samples: List[VisualSample],
    subtitles: List[SubtitleCue],
) -> List[CandidateSpot]:
    dur = meta.duration
    edge_margin = min(2.0, 0.06 * dur) if dur > 8.0 else 0.4

    raw_anchors: List[Tuple[float, str]] = []
    for c in cuts:
        if edge_margin <= c.timestamp <= (dur - edge_margin):
            raw_anchors.append((c.timestamp, "scene_cut"))
    for s in silences:
        if edge_margin <= s.midpoint <= (dur - edge_margin):
            raw_anchors.append((s.midpoint, "speech_pause"))
    for v in visual_samples:
        if v.is_black_fade and edge_margin <= v.timestamp <= (dur - edge_margin):
            raw_anchors.append((v.timestamp, "black_fade"))

    grid_count = min(14, max(5, int(dur // 18) + 4))
    for ts in np.linspace(max(edge_margin, 0.10 * dur), min(dur - edge_margin, 0.88 * dur), grid_count):
        raw_anchors.append((round(float(ts), 3), "timeline_anchor"))

    raw_anchors.sort(key=lambda x: x[0])
    merged: List[Tuple[float, set]] = []
    merge_tol = 0.6 if dur <= 30.0 else 1.25
    for ts, src in raw_anchors:
        if not merged or abs(ts - merged[-1][0]) > merge_tol:
            merged.append((ts, {src}))
        else:
            prev_ts, prev_srcs = merged[-1]
            if src == "scene_cut" and "scene_cut" not in prev_srcs:
                merged[-1] = (ts, prev_srcs | {src})
            else:
                merged[-1] = (prev_ts, prev_srcs | {src})

    v_times = np.array([v.timestamp for v in visual_samples], dtype=np.float32) if visual_samples else np.array([])
    a_times = np.array([a.timestamp for a in audio_bins], dtype=np.float32) if audio_bins else np.array([])

    candidates: List[CandidateSpot] = []
    for idx, (ts, srcs) in enumerate(merged, start=1):
        near_cuts = [c for c in cuts if abs(c.timestamp - ts) <= 1.3]
        cut_score = max((c.score for c in near_cuts), default=0.0)
        if near_cuts:
            ts = max(near_cuts, key=lambda c: c.score).timestamp

        near_sils = [s for s in silences if (s.start - 1.2) <= ts <= (s.end + 1.2)]
        pause_dur = max((s.duration for s in near_sils), default=0.0)

        energy_drop, speech_before, speech_after, mid_speech = 0.0, 0.0, 0.0, 0.0
        if len(a_times) > 0:
            before_mask = (a_times >= ts - 3.0) & (a_times < ts)
            after_mask = (a_times >= ts) & (a_times <= ts + 2.0)
            at_mask = (a_times >= ts - 0.6) & (a_times <= ts + 0.6)
            if np.any(before_mask) and np.any(after_mask):
                db_bef = float(np.mean([audio_bins[i].rms_db for i in np.where(before_mask)[0]]))
                db_aft = float(np.mean([audio_bins[i].rms_db for i in np.where(after_mask)[0]]))
                energy_drop = round(max(0.0, db_bef - db_aft), 2)
                speech_before = round(float(np.mean([audio_bins[i].speech_ratio for i in np.where(before_mask)[0]])), 2)
                speech_after = round(float(np.mean([audio_bins[i].speech_ratio for i in np.where(after_mask)[0]])), 2)
            if np.any(at_mask):
                mid_speech = float(np.mean([audio_bins[i].speech_ratio for i in np.where(at_mask)[0]]))

        motion_bef, motion_aft, sharpness, is_fade = 0.0, 0.0, 10.0, False
        hex_bef, hex_aft = "#808080", "#808080"
        if len(v_times) > 0:
            nearest_i = int(np.argmin(np.abs(v_times - ts)))
            v_cur = visual_samples[nearest_i]
            v_bef = visual_samples[max(0, nearest_i - 1)]
            v_aft = visual_samples[min(len(visual_samples) - 1, nearest_i + 1)]
            motion_bef, motion_aft = v_bef.motion, v_aft.motion
            sharpness = round(0.5 * (v_bef.sharpness + v_cur.sharpness), 2)
            is_fade = v_cur.is_black_fade or v_bef.is_black_fade
            hex_bef, hex_aft = v_bef.dominant_hex, v_aft.dominant_hex

        sub_ctx = ""
        if subtitles:
            near_subs = [
                f"[{fmt_ts(sc.start)}] {sc.text}"
                for sc in subtitles
                if (ts - 6.0) <= sc.end and sc.start <= (ts + 6.0)
            ]
            sub_ctx = " | ".join(near_subs[:3])

        pos_pct = ts / max(0.001, dur)
        pos_bonus = 18.0 if (0.12 <= pos_pct <= 0.85) else 6.0
        cut_pts = min(28.0, cut_score * 1.35) if cut_score > 0 else 0.0
        pause_pts = min(26.0, pause_dur * 22.0) if pause_dur > 0 else (10.0 if not meta.has_audio else 0.0)
        drop_pts = min(12.0, energy_drop * 0.9)
        sharp_pts = min(10.0, sharpness * 0.7)
        mid_word_pen = -18.0 if (meta.has_audio and pause_dur == 0 and mid_speech > 0.38) else 0.0

        h_score = round(
            float(np.clip(20.0 + pos_bonus + cut_pts + pause_pts + drop_pts + sharp_pts + mid_word_pen, 1.0, 99.0)),
            1,
        )
        label = (
            "cut+pause" if ("scene_cut" in srcs and pause_dur >= 0.3)
            else ("scene_cut" if "scene_cut" in srcs else ("speech_pause" if "speech_pause" in srcs else "timeline_anchor"))
        )
        candidates.append(
            CandidateSpot(
                id=idx,
                timestamp=round(ts, 3),
                source=label,
                heuristic_score=h_score,
                cut_score=round(cut_score, 2),
                pause_duration=round(pause_dur, 2),
                energy_drop_db=energy_drop,
                speech_before=speech_before,
                speech_after=speech_after,
                motion_before=round(motion_bef, 2),
                motion_after=round(motion_aft, 2),
                sharpness=sharpness,
                is_fade=is_fade,
                dominant_hex_before=hex_bef,
                dominant_hex_after=hex_aft,
                subtitle_context=sub_ctx,
            )
        )
    return candidates


# ---------------------------------------------------------------------------
# Storyboard Contact Sheets, VACE Masks & Visual Placement Previews
# ---------------------------------------------------------------------------

def render_storyboard_sheet(
    visual_samples: List[VisualSample],
    cuts: List[SceneCut],
    silences: List[SilenceSpan],
    out_path: Path,
    title: str = "Video Storyboard",
    cols: int = 4,
    rows: int = 3,
) -> Optional[Path]:
    valid = [s for s in visual_samples if s.thumb_rgb is not None]
    if not valid:
        return None

    max_tiles = cols * rows
    if len(valid) > max_tiles:
        indices = np.linspace(0, len(valid) - 1, max_tiles, dtype=int)
        chosen = [valid[i] for i in indices]
    else:
        chosen = valid

    tile_w, tile_h = 320, 180
    pad = 8
    header_h = 38
    sheet_w = cols * tile_w + (cols + 1) * pad
    sheet_h = header_h + rows * tile_h + (rows + 1) * pad

    sheet = Image.new("RGB", (sheet_w, sheet_h), (18, 20, 26))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()
    draw.text((pad + 4, 11), title, fill=(235, 240, 250), font=font)

    for idx, sample in enumerate(chosen):
        r, c = idx // cols, idx % cols
        x0 = pad + c * (tile_w + pad)
        y0 = header_h + pad + r * (tile_h + pad)

        tile_img = Image.fromarray(sample.thumb_rgb)
        if tile_img.size != (tile_w, tile_h):
            tile_img = tile_img.resize((tile_w, tile_h), Image.Resampling.BILINEAR)
        sheet.paste(tile_img, (x0, y0))

        near_cut = any(abs(cut.timestamp - sample.timestamp) <= 0.75 for cut in cuts)
        in_pause = any((sil.start - 0.25) <= sample.timestamp <= (sil.end + 0.25) for sil in silences)

        badge_text = f"#{idx + 1} {fmt_ts(sample.timestamp)}"
        tags: List[str] = []
        if near_cut:
            tags.append("CUT")
        if in_pause:
            tags.append("PAUSE")
        if sample.is_black_fade:
            tags.append("FADE")
        if tags:
            badge_text += " [" + "|".join(tags) + "]"

        pill_w = min(tile_w - 8, 8 * len(badge_text) + 10)
        draw.rectangle([x0 + 4, y0 + 4, x0 + 4 + pill_w, y0 + 22], fill=(0, 0, 0))
        border_col = (255, 196, 45) if (near_cut and in_pause) else (
            (72, 219, 251) if near_cut else ((110, 235, 131) if in_pause else (90, 95, 110))
        )
        draw.rectangle([x0, y0, x0 + tile_w - 1, y0 + tile_h - 1], outline=border_col, width=2)
        draw.text((x0 + 8, y0 + 7), badge_text, fill=(255, 255, 255), font=font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="JPEG", quality=88)
    return out_path


def render_vace_mask_and_preview(
    base_frame_png: Path,
    bbox_norm: List[float],
    mask_out_png: Path,
    preview_out_jpg: Path,
    chunk_label: str,
    target_subject: str,
    brand_request: str,
) -> Tuple[Path, Path]:
    """
    Generate:
      1. `vace_mask_wan21.png`: Binary black/white mask (feathered edges) ready
         for Wan 2.1 VACE Masked-V2V inpainting.
      2. `placement_preview.jpg`: Annotated visual mockup showing the target
         brand placement region overlaid on the video frame.
    """
    with Image.open(base_frame_png) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size

    x1 = int(round(bbox_norm[0] * w))
    y1 = int(round(bbox_norm[1] * h))
    x2 = int(round(bbox_norm[2] * w))
    y2 = int(round(bbox_norm[3] * h))

    # 1. Feathered binary VACE inpainting mask (white = generate brand asset, black = freeze host video)
    mask = Image.new("L", (w, h), 0)
    m_draw = ImageDraw.Draw(mask)
    m_draw.rounded_rectangle([x1, y1, x2, y2], radius=max(8, min(w, h) // 40), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(radius=4))
    mask_out_png.parent.mkdir(parents=True, exist_ok=True)
    mask.save(mask_out_png, format="PNG")

    # 2. Visual placement preview overlay
    rgba = rgb.convert("RGBA")
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    o_draw = ImageDraw.Draw(overlay)
    o_draw.rounded_rectangle(
        [x1, y1, x2, y2],
        radius=12,
        fill=(255, 184, 0, 58),
        outline=(255, 196, 25, 245),
        width=4,
    )
    # Top banner + target tag
    o_draw.rectangle([0, 0, w, 44], fill=(12, 15, 24, 215))
    font = ImageFont.load_default()
    banner = f"{chunk_label}  |  Target: {target_subject}  |  Brand Brief: {brand_request[:68]}"
    o_draw.text((14, 15), banner, fill=(255, 245, 214, 255), font=font)

    tag_txt = f"WAN 2.1 VACE PLACEMENT ZONE ({target_subject})"
    tag_y = max(48, y1 - 24)
    o_draw.rectangle([x1, tag_y, min(w - 6, x1 + 8 * len(tag_txt) + 16), tag_y + 22], fill=(255, 184, 0, 235))
    o_draw.text((x1 + 8, tag_y + 5), tag_txt, fill=(15, 15, 20, 255), font=font)

    preview = Image.alpha_composite(rgba, overlay).convert("RGB")
    preview_out_jpg.parent.mkdir(parents=True, exist_ok=True)
    preview.save(preview_out_jpg, format="JPEG", quality=90)
    return mask_out_png, preview_out_jpg


def encode_image_b64(image_path: Path, max_dim: int = 1280) -> Tuple[str, str]:
    with Image.open(image_path) as im:
        im_rgb = im.convert("RGB")
        w, h = im_rgb.size
        if max(w, h) > max_dim:
            scale = max_dim / float(max(w, h))
            im_rgb = im_rgb.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im_rgb.save(buf, format="JPEG", quality=86)
        return base64.b64encode(buf.getvalue()).decode("ascii"), "image/jpeg"


# ---------------------------------------------------------------------------
# LM Studio Client (Proxy-Safe + Grammar JSON Schema + Vision Routing)
# ---------------------------------------------------------------------------

class LMStudioClient:
    def __init__(self, base_url: str = "http://127.0.0.1:1234", timeout: int = 240):
        self.base_url = base_url.rstrip("/")
        if self.base_url.endswith("/v1"):
            self.base_url = self.base_url[:-3]
        self.timeout = timeout
        self.session = requests.Session()

        host = (urlparse(self.base_url).hostname or "").lower()
        if host in ("localhost", "127.0.0.1", "::1") or host.startswith(("192.168.", "10.", "172.")):
            self.session.trust_env = False

    def list_models_detailed(self) -> List[Dict[str, Any]]:
        try:
            r = self.session.get(f"{self.base_url}/api/v0/models", timeout=10)
            if r.status_code == 200:
                return r.json().get("data", [])
        except Exception:
            pass
        r = self.session.get(f"{self.base_url}/v1/models", timeout=10)
        r.raise_for_status()
        return r.json().get("data", [])

    def resolve_gemma_and_vision(
        self,
        requested_model: Optional[str] = None,
        vision_helper: str = "none",
    ) -> Tuple[str, bool, Optional[str], Dict[str, Any]]:
        models = self.list_models_detailed()
        if not models:
            raise RuntimeError(f"Connected to LM Studio at {self.base_url}, but no models were returned.")

        chosen: Optional[Dict[str, Any]] = None
        if requested_model and requested_model.lower() != "auto":
            req_low = requested_model.lower()
            chosen = next((m for m in models if m.get("id", "").lower() == req_low), None)
            if not chosen:
                chosen = next((m for m in models if req_low in m.get("id", "").lower()), None)
            if not chosen:
                avail = ", ".join(m.get("id", "?") for m in models)
                raise RuntimeError(f"Requested model '{requested_model}' not found. Available: {avail}")
        else:
            def rank(m: Dict[str, Any]) -> Tuple[int, int, int]:
                mid = m.get("id", "").lower()
                mtype = m.get("type", "llm")
                if mtype == "embeddings":
                    return (-1, 0, 0)
                is_gemma_26b = int("gemma" in mid and ("26b" in mid or "27b" in mid))
                is_gemma = int("gemma" in mid or m.get("arch", "").startswith("gemma"))
                is_loaded = int(m.get("state") == "loaded")
                return (is_gemma_26b * 2 + is_gemma, is_loaded, int(mtype == "vlm"))

            valid_models = [m for m in models if m.get("type") != "embeddings"]
            chosen = max(valid_models, key=rank)

        model_id = chosen["id"]
        supports_vision = chosen.get("type") == "vlm"

        helper_id: Optional[str] = None
        if not supports_vision and vision_helper and vision_helper.lower() not in ("none", "off", "false"):
            vh_low = vision_helper.lower()
            vlms = [m for m in models if m.get("type") == "vlm"]
            if vh_low == "auto":
                if vlms:
                    vlms_sorted = sorted(
                        vlms,
                        key=lambda m: (
                            int(m.get("state") == "loaded"),
                            int("8b" in m.get("id", "").lower() or "7b" in m.get("id", "").lower()),
                        ),
                        reverse=True,
                    )
                    helper_id = vlms_sorted[0]["id"]
            else:
                match = next((m for m in models if vh_low in m.get("id", "").lower()), None)
                if match:
                    helper_id = match["id"]

        return model_id, supports_vision, helper_id, chosen

    def chat_json(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        image_paths: Optional[List[Path]] = None,
        json_schema: Optional[Dict[str, Any]] = None,
        reasoning_effort: str = "none",
        max_tokens: int = 1400,
        temperature: float = 0.15,
    ) -> Dict[str, Any]:
        if image_paths:
            user_content: Any = [{"type": "text", "text": user_prompt}]
            for img_p in image_paths:
                b64, mime = encode_image_b64(img_p)
                user_content.append(
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}
                )
        else:
            user_content = user_prompt

        payload: Dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens if reasoning_effort == "none" else max(max_tokens, 6144),
        }
        if reasoning_effort in ("none", "low", "medium", "high"):
            payload["reasoning_effort"] = reasoning_effort
        if json_schema is not None:
            payload["response_format"] = {"type": "json_schema", "json_schema": json_schema}

        resp = self.session.post(
            f"{self.base_url}/v1/chat/completions", json=payload, timeout=self.timeout
        )
        if resp.status_code >= 400:
            body = resp.text[:600]
            low_body = body.lower()
            if image_paths and "does not support image" in low_body:
                return self.chat_json(
                    model=model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    image_paths=None,
                    json_schema=json_schema,
                    reasoning_effort=reasoning_effort,
                    max_tokens=max_tokens,
                    temperature=temperature,
                )
            if ("reasoning_effort" in payload or "response_format" in payload) and (
                "reasoning" in low_body or "response_format" in low_body or "schema" in low_body
            ):
                payload.pop("reasoning_effort", None)
                payload.pop("response_format", None)
                payload["max_tokens"] = max(max_tokens, 4096)
                resp = self.session.post(
                    f"{self.base_url}/v1/chat/completions", json=payload, timeout=self.timeout
                )
            if resp.status_code >= 400:
                raise RuntimeError(f"LM Studio HTTP {resp.status_code}: {resp.text[:600]}")

        data = resp.json()
        msg = data["choices"][0]["message"]
        raw_content = (msg.get("content") or "").strip()
        if not raw_content and msg.get("reasoning_content"):
            raw_content = msg["reasoning_content"]
        return extract_json_object(raw_content)

    def caption_storyboard(self, vlm_model: str, sheet_path: Path, context_note: str, brand_request: str) -> str:
        payload = {
            "model": vlm_model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                f"Inspect this numbered video storyboard ({context_note}). "
                                f"A brand wants to customize the video with: '{brand_request}'. "
                                "For each tile (#1, #2, ...), note its burned-in timestamp, visible surfaces/objects "
                                "(e.g. desk, table, person's shirt/torso, wall, background), camera stability, "
                                "and normalized [x1, y1, x2, y2] coordinates where the brand placement would fit naturally."
                            ),
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{encode_image_b64(sheet_path)[0]}"},
                        },
                    ],
                }
            ],
            "temperature": 0.1,
            "max_tokens": 1400,
        }
        resp = self.session.post(
            f"{self.base_url}/v1/chat/completions", json=payload, timeout=self.timeout
        )
        resp.raise_for_status()
        msg = resp.json()["choices"][0]["message"]
        return (msg.get("content") or "").strip()


def extract_json_object(text: str) -> Dict[str, Any]:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    cleaned = re.sub(r"<\|thought\|>.*?<\|/thought\|>", "", cleaned, flags=re.DOTALL)
    cleaned = cleaned.strip()

    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        try:
            return json.loads(fence.group(1))
        except json.JSONDecodeError:
            pass

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        snippet = cleaned[start : end + 1]
        try:
            return json.loads(snippet)
        except json.JSONDecodeError:
            repaired = re.sub(r",\s*([}\]])", r"\1", snippet)
            return json.loads(repaired)

    raise ValueError(f"Could not parse JSON from model response: {cleaned[:400]}")


# ---------------------------------------------------------------------------
# Gemma 26B Schemas & Coarse-to-Fine Brand Placement Reasoning
# ---------------------------------------------------------------------------

STAGE1_JSON_SCHEMA: Dict[str, Any] = {
    "name": "coarse_scene_shortlist",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "macro_reasoning": {"type": "string"},
            "top_scene_ids": {"type": "array", "items": {"type": "integer"}},
        },
        "required": ["macro_reasoning", "top_scene_ids"],
        "additionalProperties": False,
    },
}

BRAND_PLACEMENT_JSON_SCHEMA: Dict[str, Any] = {
    "name": "brand_placement_decision",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "editorial_reasoning": {
                "type": "string",
                "description": "2-4 sentences explaining why this continuous scene and spatial location best fit the brand request.",
            },
            "selected_scene_id": {"type": "integer"},
            "placement_category": {
                "type": "string",
                "enum": [
                    "surface_object",
                    "apparel_logo",
                    "background_prop",
                    "handheld_item",
                    "cutaway_interstitial",
                ],
            },
            "adspot_start_sec": {"type": "number"},
            "adspot_end_sec": {"type": "number"},
            "ad_insertion_cut_sec": {"type": "number"},
            "target_surface_or_subject": {
                "type": "string",
                "description": "Concise SAM2/VACE tracking target noun phrase, e.g. 'wooden studio desk surface' or 'speaker shirt chest'.",
            },
            "mask_bbox_norm": {
                "type": "array",
                "items": {"type": "number"},
                "description": "Normalized [x_min, y_min, x_max, y_max] values between 0.0 and 1.0 indicating where in the frame to place the brand asset.",
            },
            "confidence_score": {
                "type": "integer",
                "description": "Confidence score from 1 to 100.",
            },
            "runner_up_spots": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "start_sec": {"type": "number"},
                        "end_sec": {"type": "number"},
                        "score": {"type": "integer"},
                        "reason": {"type": "string"},
                    },
                    "required": ["start_sec", "end_sec", "score", "reason"],
                    "additionalProperties": False,
                },
            },
            "wan21_vace_inpaint_prompt": {
                "type": "string",
                "description": "Detailed Wan 2.1 VACE Masked Video-to-Video prompt blending the requested brand object/logo into the host video's lighting, perspective, shadows, and motion.",
            },
            "wan21_flf2v_bridge_prompt": {
                "type": "string",
                "description": "Alternative Wan 2.1 First-Last-Frame / I2V prompt if generating a standalone cut-in transition.",
            },
            "wan21_chunk_continuity_guide": {
                "type": "string",
                "description": "Instructions ensuring visual consistency across sequential 30s chunks (Chunk 1 -> Chunk 2 -> ...).",
            },
            "wan21_negative_prompt": {"type": "string"},
        },
        "required": [
            "editorial_reasoning",
            "selected_scene_id",
            "placement_category",
            "adspot_start_sec",
            "adspot_end_sec",
            "ad_insertion_cut_sec",
            "target_surface_or_subject",
            "mask_bbox_norm",
            "confidence_score",
            "runner_up_spots",
            "wan21_vace_inpaint_prompt",
            "wan21_flf2v_bridge_prompt",
            "wan21_chunk_continuity_guide",
            "wan21_negative_prompt",
        ],
        "additionalProperties": False,
    },
}


def run_gemma_brand_placement_director(
    client: LMStudioClient,
    gemma_model: str,
    gemma_has_vision: bool,
    vlm_helper: Optional[str],
    meta: VideoMetadata,
    video_path: Path,
    ffmpeg_bin: str,
    scenes: List[ContinuousScene],
    candidates: List[CandidateSpot],
    visual_samples: List[VisualSample],
    silences: List[SilenceSpan],
    cuts: List[SceneCut],
    storyboard_dir: Path,
    brand_request: str,
    adspot_duration_arg: str,
    chunk_size: float,
    reasoning_effort: str = "none",
) -> Dict[str, Any]:
    overview_sheet = render_storyboard_sheet(
        visual_samples=visual_samples,
        cuts=cuts,
        silences=silences,
        out_path=storyboard_dir / "overview_storyboard.jpg",
        title=f"Overview Storyboard ({fmt_ts(0)} - {fmt_ts(meta.duration)})",
    )

    zoomed_sheets: List[Path] = []
    vlm_notes: List[str] = []
    effective_brief = brand_request or "Natural in-scene product placement on a stable visible surface or apparel"

    # Coarse Stage 1 when there are many scenes on a >3 min video
    active_scenes = scenes
    if meta.duration > 180.0 and len(scenes) > 10:
        print(f"[Stage 1/2] Gemma 26B scanning {len(scenes)} continuous scenes across {fmt_ts(meta.duration)} video...")
        s_lines = ["scene_id | start..end (dur) | stability | motion | sharp | speech | color | score | dialogue"]
        for sc in scenes:
            s_lines.append(
                f"{sc.scene_id} | {sc.start_sec:.1f}..{sc.end_sec:.1f}s ({sc.duration_sec:.1f}s) | "
                f"{sc.motion_stability} | {sc.avg_motion} | {sc.avg_sharpness} | {sc.speech_activity} | "
                f"{sc.dominant_hex} | {sc.suitability_score} | {sc.dialogue_excerpt}"
            )
        try:
            s1 = client.chat_json(
                model=gemma_model,
                system_prompt=(
                    "You are an AI Virtual Product Placement Director. Pick the TOP 3 continuous scenes "
                    "best suited for seamlessly customizing the video according to the Brand Request."
                ),
                user_prompt=f"BRAND REQUEST: {effective_brief}\n\nSCENES:\n" + "\n".join(s_lines),
                image_paths=[overview_sheet] if (gemma_has_vision and overview_sheet) else None,
                json_schema=STAGE1_JSON_SCHEMA,
                reasoning_effort=reasoning_effort,
                max_tokens=500,
            )
            chosen_ids = set(int(i) for i in s1.get("top_scene_ids", [])[:3])
            active_scenes = [sc for sc in scenes if sc.scene_id in chosen_ids] or sorted(
                scenes, key=lambda x: x.suitability_score, reverse=True
            )[:4]
        except Exception:
            active_scenes = sorted(scenes, key=lambda x: x.suitability_score, reverse=True)[:4]

        print(f"[Stage 2/2] Zooming into top {len(active_scenes)} candidate scenes...")
        for z_idx, sc in enumerate(active_scenes[:3], start=1):
            z_dur = min(90.0, sc.duration_sec)
            z_vis = sample_visual_timeline(
                video_path=video_path,
                ffmpeg_bin=ffmpeg_bin,
                interval_sec=max(1.0, round(z_dur / 12.0, 2)),
                start_sec=sc.start_sec,
                duration_sec=z_dur,
                keep_thumbs=True,
            )
            z_cuts = [c for c in cuts if sc.start_sec <= c.timestamp <= sc.start_sec + z_dur]
            z_sils = [s for s in silences if s.end >= sc.start_sec and s.start <= sc.start_sec + z_dur]
            zp = render_storyboard_sheet(
                visual_samples=z_vis,
                cuts=z_cuts,
                silences=z_sils,
                out_path=storyboard_dir / f"zoom_scene_{sc.scene_id}.jpg",
                title=f"Scene #{sc.scene_id}: {fmt_ts(sc.start_sec)} - {fmt_ts(sc.end_sec)} ({sc.duration_sec:.1f}s)",
            )
            if zp:
                zoomed_sheets.append(zp)
                if vlm_helper:
                    print(f"  [VLM Helper] Inspecting {zp.name} with {vlm_helper} for '{effective_brief}'...")
                    vlm_notes.append(
                        f"=== Scene #{sc.scene_id} Visual Inspection ===\n"
                        + client.caption_storyboard(vlm_helper, zp, f"Scene #{sc.scene_id}", effective_brief)
                    )
    else:
        print(f"[Dense Scene Analysis] Evaluating {len(scenes)} continuous scene(s) across {fmt_ts(meta.duration)} with Gemma 26B...")
        if overview_sheet and vlm_helper:
            print(f"  [VLM Helper] Inspecting {overview_sheet.name} with {vlm_helper} for '{effective_brief}'...")
            vlm_notes.append(
                "=== Overview Visual Storyboard Inspection ===\n"
                + client.caption_storyboard(vlm_helper, overview_sheet, "Full video overview", effective_brief)
            )

    scene_table = [
        "scene_id | start_sec | end_sec | dur_sec | camera_stability | motion | sharp | luma | speech_act | hex_color | suit_score | dialogue"
    ]
    for sc in sorted(active_scenes, key=lambda s: s.start_sec)[:14]:
        scene_table.append(
            f"{sc.scene_id} | {sc.start_sec:.2f} | {sc.end_sec:.2f} | {sc.duration_sec:.2f} | "
            f"{sc.motion_stability} | {sc.avg_motion} | {sc.avg_sharpness} | {sc.avg_luma} | "
            f"{sc.speech_activity} | {sc.dominant_hex} | {sc.suitability_score} | {sc.dialogue_excerpt}"
        )

    top_cands = sorted(candidates, key=lambda c: c.heuristic_score, reverse=True)[:10]
    cand_table = ["id | sec | type | score | cut_str | pause_s | colors_bef->aft"]
    for c in sorted(top_cands, key=lambda x: x.timestamp):
        cand_table.append(
            f"{c.id} | {c.timestamp:.2f} | {c.source} | {c.heuristic_score} | "
            f"{c.cut_score} | {c.pause_duration}s | {c.dominant_hex_before}->{c.dominant_hex_after}"
        )

    dur_instruction = (
        f"Requested ad-spot total length: `{adspot_duration_arg}` seconds "
        f"(note: spans > {chunk_size:.0f}s are automatically sliced into iterative {chunk_size:.0f}s chunks "
        f"again and again until the entire `[adspot_start_sec, adspot_end_sec]` span is completed!). "
        "If `auto`, choose the full continuous `[start_sec, end_sec]` of the best matching scene (even if it is "
        "45s, 75s, or 120s+ long!)."
    )

    final_sys = (
        "You are a Senior Virtual Product Placement Director & Wan 2.1 VACE Video Customization Architect.\n"
        "A brand wants to customize an existing video (for example: placing a soda can on a desk, putting a "
        "brand logo on a speaker's shirt, adding signage on a wall, or inserting an ad transition).\n"
        "Analyze the video's continuous scenes, camera stability, speech presence, lighting/colors, and "
        "any visual storyboard notes to:\n"
        "1. Select the best continuous scene & `[adspot_start_sec, adspot_end_sec]` span (steady tripod/presenter "
        "scenes with sustained duration and good sharpness are ideal for persistent object/apparel placement).\n"
        "2. Predict `placement_category`, `target_surface_or_subject` (for SAM2/VACE mask tracking), and "
        "normalized `mask_bbox_norm` `[x_min, y_min, x_max, y_max]` (`0.0..1.0`, where `(0,0)` is top-left and "
        "`(1,1)` is bottom-right; e.g. desk foreground corner `[0.64, 0.60, 0.82, 0.88]`, speaker chest logo "
        "`[0.42, 0.52, 0.58, 0.70]`, background wall `[0.65, 0.15, 0.90, 0.45]`).\n"
        "3. Write a rich `wan21_vace_inpaint_prompt` for Wan 2.1 VACE Masked-V2V + Reference-to-Video so the "
        "customized object/logo matches perspective, lighting, shadows, or fabric folds seamlessly across "
        f"every sequential {chunk_size:.0f}s chunk."
    )

    vlm_block = ("\n\nVISUAL STORYBOARD DESCRIPTIONS:\n" + "\n\n".join(vlm_notes)) if vlm_notes else ""
    final_user = (
        f"VIDEO: {Path(meta.path).name} | Total Duration={meta.duration:.2f}s ({fmt_ts(meta.duration)}) | "
        f"{meta.width}x{meta.height}@{meta.fps}fps | Audio={meta.has_audio}\n"
        f"BRAND REQUEST: {effective_brief}\n"
        f"DURATION & CHUNKING POLICY: {dur_instruction}\n\n"
        "CONTINUOUS SCENES:\n" + "\n".join(scene_table) + "\n\n"
        "TRANSITION / CUT ANCHORS:\n" + "\n".join(cand_table) + vlm_block
    )

    imgs = None
    if gemma_has_vision:
        imgs = zoomed_sheets[:3] if zoomed_sheets else ([overview_sheet] if overview_sheet else None)

    try:
        return client.chat_json(
            model=gemma_model,
            system_prompt=final_sys,
            user_prompt=final_user,
            image_paths=imgs,
            json_schema=BRAND_PLACEMENT_JSON_SCHEMA,
            reasoning_effort=reasoning_effort,
            max_tokens=1300,
            temperature=0.15,
        )
    except Exception as exc:
        print(f"  [!] Gemma JSON fallback triggered ({exc}); selecting highest-suitability continuous scene.")
        best_sc = max(scenes, key=lambda s: s.suitability_score)
        low_req = effective_brief.lower()
        if any(k in low_req for k in ("shirt", "chest", "hoodie", "jacket", "logo on", "wear")):
            cat, subj, bbox = "apparel_logo", "speaker shirt chest torso", [0.42, 0.52, 0.58, 0.70]
        elif any(k in low_req for k in ("wall", "poster", "sign", "shelf", "background")):
            cat, subj, bbox = "background_prop", "background studio wall", [0.66, 0.16, 0.90, 0.44]
        else:
            cat, subj, bbox = "surface_object", "foreground desk / table surface", [0.64, 0.60, 0.82, 0.88]

        return {
            "editorial_reasoning": (
                f"Selected Scene #{best_sc.scene_id} ({fmt_ts(best_sc.start_sec)}-{fmt_ts(best_sc.end_sec)}, "
                f"{best_sc.duration_sec:.1f}s) due to {best_sc.motion_stability} framing and high visual sharpness."
            ),
            "selected_scene_id": best_sc.scene_id,
            "placement_category": cat,
            "adspot_start_sec": best_sc.start_sec,
            "adspot_end_sec": best_sc.end_sec,
            "ad_insertion_cut_sec": best_sc.start_sec,
            "target_surface_or_subject": subj,
            "mask_bbox_norm": bbox,
            "confidence_score": int(round(best_sc.suitability_score)),
            "runner_up_spots": [],
            "wan21_vace_inpaint_prompt": (
                f"{effective_brief}, seamlessly integrated into the scene with realistic perspective, "
                f"natural contact shadows, matching {best_sc.dominant_hex} ambient lighting, photorealistic, 4k."
            ),
            "wan21_flf2v_bridge_prompt": f"Smooth commercial transition featuring {effective_brief}, photorealistic.",
            "wan21_chunk_continuity_guide": (
                "Condition each subsequent 30s chunk on the final output frame of the previous chunk and reuse "
                "the exact brand product reference image and placement mask coordinates."
            ),
            "wan21_negative_prompt": "floating object, mismatched lighting, flickering logo, warped text, blurry, watermark",
        }


# ---------------------------------------------------------------------------
# FFmpeg Clip Extraction, Iterative 30s Chunk Exporter & Audio-Safe Stitchers
# ---------------------------------------------------------------------------

def extract_video_clip(
    ffmpeg_bin: str,
    video_path: Path,
    start_sec: float,
    duration_sec: float,
    out_path: Path,
    fast_copy: bool = False,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if fast_copy:
        cmd = [
            ffmpeg_bin, "-y", "-hide_banner", "-v", "error",
            "-ss", f"{start_sec:.3f}",
            "-i", str(video_path),
            "-t", f"{duration_sec:.3f}",
            "-c", "copy",
            str(out_path),
        ]
    else:
        cmd = [
            ffmpeg_bin, "-y", "-hide_banner", "-v", "error",
            "-ss", f"{start_sec:.3f}",
            "-i", str(video_path),
            "-t", f"{duration_sec:.3f}",
            "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            str(out_path),
        ]
    subprocess.run(cmd, check=True)
    return out_path


def extract_single_frame(
    ffmpeg_bin: str,
    video_path: Path,
    timestamp_sec: float,
    out_png: Path,
) -> Path:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin, "-y", "-hide_banner", "-v", "error",
        "-ss", f"{max(0.0, timestamp_sec):.3f}",
        "-i", str(video_path),
        "-frames:v", "1",
        str(out_png),
    ]
    subprocess.run(cmd, check=True)
    return out_png


def save_wan21_resized_frame(src_png: Path, dst_png: Path, target_w: int, target_h: int) -> Path:
    with Image.open(src_png) as im:
        im_rgb = im.convert("RGB")
        src_w, src_h = im_rgb.size
        target_aspect = target_w / float(target_h)
        src_aspect = src_w / float(src_h)

        if src_aspect > target_aspect:
            new_w = int(round(src_h * target_aspect))
            left = (src_w - new_w) // 2
            cropped = im_rgb.crop((left, 0, left + new_w, src_h))
        else:
            new_h = int(round(src_w / target_aspect))
            top = (src_h - new_h) // 2
            cropped = im_rgb.crop((0, top, src_w, top + new_h))

        resized = cropped.resize((target_w, target_h), Image.Resampling.LANCZOS)
        dst_png.parent.mkdir(parents=True, exist_ok=True)
        resized.save(dst_png, format="PNG")
    return dst_png


def export_iterative_30s_chunks(
    ffmpeg_bin: str,
    video_path: Path,
    meta: VideoMetadata,
    chunks_bounds: List[Tuple[float, float]],
    out_dir: Path,
    wan_w: int,
    wan_h: int,
    wan_tier: str,
    bbox_norm: List[float],
    target_subject: str,
    placement_category: str,
    brand_request: str,
    vace_prompt: str,
    continuity_guide: str,
    negative_prompt: str,
    brand_image_path: str,
    fast_copy: bool,
) -> List[Dict[str, Any]]:
    """
    Iterate 30s chunk after 30s chunk across the full `[adspot_start, adspot_end]`
    span, exporting each chunk's control video, boundary frames, feathered VACE
    mask, visual placement preview, and frame-chained VACE job manifest.
    """
    chunks_root = out_dir / "chunks"
    chunks_root.mkdir(parents=True, exist_ok=True)
    total = len(chunks_bounds)
    manifests: List[Dict[str, Any]] = []

    for idx, (c_start, c_end) in enumerate(chunks_bounds, start=1):
        c_dur = round(c_end - c_start, 3)
        c_name = f"chunk_{idx:03d}"
        c_dir = chunks_root / c_name
        c_dir.mkdir(parents=True, exist_ok=True)

        print(f"      -> Exporting {c_name} ({idx}/{total}): {fmt_ts(c_start)} -> {fmt_ts(c_end)} ({c_dur:.1f}s)")
        src_clip = extract_video_clip(
            ffmpeg_bin=ffmpeg_bin,
            video_path=video_path,
            start_sec=c_start,
            duration_sec=c_dur,
            out_path=c_dir / "source_chunk.mp4",
            fast_copy=fast_copy,
        )

        raw_first = extract_single_frame(ffmpeg_bin, video_path, c_start, c_dir / "_native_first.png")
        raw_last = extract_single_frame(
            ffmpeg_bin, video_path, max(c_start, c_end - 0.05), c_dir / "_native_last.png"
        )
        first_wan = save_wan21_resized_frame(raw_first, c_dir / "first_frame_wan21.png", wan_w, wan_h)
        last_wan = save_wan21_resized_frame(raw_last, c_dir / "last_frame_wan21.png", wan_w, wan_h)
        raw_first.unlink(missing_ok=True)
        raw_last.unlink(missing_ok=True)

        mask_png, preview_jpg = render_vace_mask_and_preview(
            base_frame_png=first_wan,
            bbox_norm=bbox_norm,
            mask_out_png=c_dir / "vace_mask_wan21.png",
            preview_out_jpg=c_dir / "placement_preview.jpg",
            chunk_label=f"Chunk {idx}/{total} [{fmt_ts(c_start)} - {fmt_ts(c_end)}]",
            target_subject=target_subject,
            brand_request=brand_request or "Brand Placement",
        )

        prev_expected_out = (
            str((chunks_root / f"chunk_{idx - 1:03d}" / "wan21_edited_chunk.mp4").resolve())
            if idx > 1
            else None
        )
        expected_out = str((c_dir / "wan21_edited_chunk.mp4").resolve())

        # Wan 2.1 VACE native sub-window schedule (81 frames @ 16fps = ~5.0s per diffusion window,
        # chained 6x inside each 30s chunk with 4-frame overlap for flicker-free temporal locking)
        rec_fps = 16
        sub_win_sec = 5.0
        num_vace_windows = max(1, int(math.ceil(c_dur / sub_win_sec)))

        job_spec = {
            "chunk_index": idx,
            "total_chunks": total,
            "chunk_id": c_name,
            "start_sec": c_start,
            "end_sec": c_end,
            "duration_sec": c_dur,
            "timecode_range": f"{fmt_ts_ffmpeg(c_start)} -> {fmt_ts_ffmpeg(c_end)}",
            "placement_category": placement_category,
            "sam2_tracking_prompt": target_subject,
            "mask_bbox_norm": bbox_norm,
            "wan21_vace_inputs": {
                "control_video": str(src_clip),
                "static_vace_mask_png": str(mask_png),
                "brand_reference_image": str(Path(brand_image_path).resolve()) if brand_image_path else "<optional_brand_product_or_logo.png>",
                "first_frame_anchor": str(first_wan),
                "last_frame_anchor": str(last_wan),
                "chain_from_previous_chunk_output": prev_expected_out,
                "expected_edited_output_path": expected_out,
                "target_resolution": {"width": wan_w, "height": wan_h, "tier": wan_tier},
                "recommended_vace_fps": rec_fps,
                "internal_5s_subwindows_count": num_vace_windows,
                "vace_prompt": vace_prompt,
                "continuity_guide": continuity_guide,
                "negative_prompt": negative_prompt,
            },
            "placement_preview_jpg": str(preview_jpg),
        }
        job_path = c_dir / "vace_chunk_job.json"
        job_path.write_text(json.dumps(job_spec, indent=2), encoding="utf-8")
        manifests.append(job_spec)

    return manifests


def replace_edited_chunks_into_video(
    report_json_path: Path,
    edited_chunks_arg: str = "",
    out_video_path: Optional[Path] = None,
) -> Path:
    """
    Assemble all Wan 2.1 VACE edited 30s chunks (`chunk_001`, `chunk_002`, ...)
    back into the original full-length video `[0..adspot_start] + [edited_adspot] + [adspot_end..end]`
    while preserving 100% of the original video's synchronized dialogue/audio track!
    """
    ffmpeg_bin, _ = ensure_ffmpeg()
    report = json.loads(report_json_path.read_text(encoding="utf-8"))
    report_dir = report_json_path.parent

    host_meta = report["video_metadata"]
    src_video = Path(host_meta["path"])
    w, h = int(host_meta["width"]), int(host_meta["height"])
    fps = float(host_meta["fps"])
    total_dur = float(host_meta["duration"])
    has_audio = bool(host_meta["has_audio"])

    span = report["adspot_span"]
    span_start = float(span["start_sec"])
    span_end = float(span["end_sec"])
    chunks_info = report["iterative_30s_chunks"]

    # Resolve edited chunk video files:
    #   1) comma-separated list, or 2) directory containing chunk_001*.mp4, or
    #   3) default `expected_edited_output_path` inside each chunk folder.
    edited_files: List[Path] = []
    if edited_chunks_arg and "," in edited_chunks_arg:
        edited_files = [Path(p.strip()).resolve() for p in edited_chunks_arg.split(",") if p.strip()]
    elif edited_chunks_arg and Path(edited_chunks_arg).is_dir():
        c_dir = Path(edited_chunks_arg).resolve()
        edited_files = sorted(c_dir.glob("*.mp4"))
    elif edited_chunks_arg and Path(edited_chunks_arg).is_file():
        edited_files = [Path(edited_chunks_arg).resolve()]
    else:
        for ch in chunks_info:
            expected = Path(ch["wan21_vace_inputs"]["expected_edited_output_path"])
            edited_files.append(expected)

    if len(edited_files) != len(chunks_info):
        raise ValueError(
            f"Expected {len(chunks_info)} edited chunk file(s) matching report chunks, got {len(edited_files)}."
        )
    for ef in edited_files:
        if not ef.exists():
            raise FileNotFoundError(f"Edited chunk video not found: {ef}")

    work_dir = report_dir / "chunks" / "_restitch_tmp"
    work_dir.mkdir(parents=True, exist_ok=True)

    vf_norm = (
        f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps:.3f},format=yuv420p"
    )

    video_segments: List[Path] = []
    # 1. Pre-adspot original video segment (video-only; original audio is muxed cleanly at the end!)
    if span_start >= 0.08:
        pre_v = work_dir / "00_pre_host.mp4"
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-hide_banner", "-v", "error",
                "-ss", "0.000", "-i", str(src_video), "-t", f"{span_start:.3f}",
                "-an", "-vf", vf_norm, "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                str(pre_v),
            ],
            check=True,
        )
        video_segments.append(pre_v)

    # 2. Each normalized 30s Wan 2.1 VACE edited chunk (exact chunk duration locked to prevent audio drift)
    for idx, (ef, ch_meta) in enumerate(zip(edited_files, chunks_info), start=1):
        c_dur = float(ch_meta["duration_sec"])
        norm_c = work_dir / f"{idx:02d}_norm_chunk.mp4"
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-hide_banner", "-v", "error",
                "-i", str(ef),
                "-t", f"{c_dur:.3f}",
                "-an", "-vf", vf_norm, "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                str(norm_c),
            ],
            check=True,
        )
        video_segments.append(norm_c)

    # 3. Post-adspot original video segment
    rem_dur = total_dur - span_end
    if rem_dur >= 0.08:
        post_v = work_dir / "99_post_host.mp4"
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-hide_banner", "-v", "error",
                "-ss", f"{span_end:.3f}", "-i", str(src_video), "-t", f"{rem_dur:.3f}",
                "-an", "-vf", vf_norm, "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                str(post_v),
            ],
            check=True,
        )
        video_segments.append(post_v)

    # Concatenate video segments & mux original full-length host audio track directly from `src_video`!
    final_out = out_video_path or (report_dir / "customized_full_video.mp4")
    inputs: List[str] = []
    v_labels: List[str] = []
    for i, seg in enumerate(video_segments):
        inputs += ["-i", str(seg)]
        v_labels.append(f"[{i}:v:0]")

    filter_complex = f"{''.join(v_labels)}concat=n={len(video_segments)}:v=1:a=0[outv]"
    if has_audio:
        audio_input_idx = len(video_segments)
        inputs += ["-i", str(src_video)]
        cmd_final = [
            ffmpeg_bin, "-y", "-hide_banner", "-v", "error",
            *inputs,
            "-filter_complex", filter_complex,
            "-map", "[outv]",
            "-map", f"{audio_input_idx}:a:0",
            "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            "-c:a", "aac", "-b:a", "192k",
            "-shortest",
            "-movflags", "+faststart",
            str(final_out),
        ]
    else:
        cmd_final = [
            ffmpeg_bin, "-y", "-hide_banner", "-v", "error",
            *inputs,
            "-filter_complex", filter_complex,
            "-map", "[outv]",
            "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            "-movflags", "+faststart",
            str(final_out),
        ]

    subprocess.run(cmd_final, check=True)
    return final_out


def stitch_cutaway_wan21_ad(
    report_json_path: Path,
    wan_ad_video_path: Path,
    out_video_path: Optional[Path] = None,
    into_full_video: bool = False,
) -> Path:
    """Splice an interstitial cut-away Wan 2.1 ad clip at `ad_insertion_timestamp_sec`."""
    ffmpeg_bin, ffprobe_bin = ensure_ffmpeg()
    report = json.loads(report_json_path.read_text(encoding="utf-8"))
    report_dir = report_json_path.parent

    host_meta = report["video_metadata"]
    w, h = int(host_meta["width"]), int(host_meta["height"])
    fps = float(host_meta["fps"])
    host_has_audio = bool(host_meta["has_audio"])
    ad_meta = probe_video(wan_ad_video_path, ffprobe_bin)

    src_video = Path(host_meta["path"])
    ad_ts = float(report["ad_spot"]["ad_insertion_timestamp_sec"])
    work_dir = report_dir / "wan21_bundle"
    work_dir.mkdir(parents=True, exist_ok=True)

    if into_full_video:
        pre_clip = extract_video_clip(ffmpeg_bin, src_video, 0.0, ad_ts, work_dir / "_tmp_full_pre.mp4")
        post_clip = extract_video_clip(
            ffmpeg_bin, src_video, ad_ts, max(0.1, float(host_meta["duration"]) - ad_ts), work_dir / "_tmp_full_post.mp4"
        )
        default_out = report_dir / "full_video_with_wan21_ad.mp4"
    else:
        pre_clip = Path(report["outputs"]["wan21_pre_ad_clip"])
        post_clip = Path(report["outputs"]["wan21_post_ad_clip"])
        default_out = report_dir / "selected_30s_with_wan21_ad.mp4"

    final_out = out_video_path or default_out
    norm_ad = work_dir / "_normalized_wan21_ad.mp4"
    vf_scale = (
        f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps:.3f},format=yuv420p"
    )
    if host_has_audio and not ad_meta.has_audio:
        cmd_norm = [
            ffmpeg_bin, "-y", "-hide_banner", "-v", "error",
            "-i", str(wan_ad_video_path),
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
            "-vf", vf_scale, "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            "-c:a", "aac", "-b:a", "192k", "-shortest", str(norm_ad),
        ]
    elif host_has_audio and ad_meta.has_audio:
        cmd_norm = [
            ffmpeg_bin, "-y", "-hide_banner", "-v", "error",
            "-i", str(wan_ad_video_path),
            "-vf", vf_scale, "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k", str(norm_ad),
        ]
    else:
        cmd_norm = [
            ffmpeg_bin, "-y", "-hide_banner", "-v", "error",
            "-i", str(wan_ad_video_path),
            "-vf", vf_scale, "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18", str(norm_ad),
        ]
    subprocess.run(cmd_norm, check=True)

    segments = [p for p in (pre_clip, norm_ad, post_clip) if p.exists() and p.stat().st_size > 0]
    inputs: List[str] = []
    filter_parts: List[str] = []
    for idx, seg in enumerate(segments):
        inputs += ["-i", str(seg)]
        filter_parts.append(f"[{idx}:v:0][{idx}:a:0]" if host_has_audio else f"[{idx}:v:0]")

    a_flag = "1" if host_has_audio else "0"
    out_maps = ["-map", "[outv]", "-map", "[outa]"] if host_has_audio else ["-map", "[outv]"]
    out_streams = "[outv][outa]" if host_has_audio else "[outv]"
    filter_complex = f"{''.join(filter_parts)}concat=n={len(segments)}:v=1:a={a_flag}{out_streams}"

    subprocess.run(
        [
            ffmpeg_bin, "-y", "-hide_banner", "-v", "error",
            *inputs, "-filter_complex", filter_complex, *out_maps,
            "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            *(["-c:a", "aac", "-b:a", "192k"] if host_has_audio else []),
            "-movflags", "+faststart", str(final_out),
        ],
        check=True,
    )
    return final_out


# ---------------------------------------------------------------------------
# Main Pipeline Orchestrator
# ---------------------------------------------------------------------------

def analyze_video_pipeline(args: argparse.Namespace) -> Path:
    t_begin = time.time()
    ffmpeg_bin, ffprobe_bin = ensure_ffmpeg()

    video_path = Path(args.video).resolve()
    if not video_path.exists():
        raise FileNotFoundError(f"Input video not found: {video_path}")

    brand_request = (args.brand_request or args.ad_brief or "").strip()

    out_dir = (
        Path(args.output_dir).resolve()
        if args.output_dir
        else Path.cwd() / "output" / f"{video_path.stem}_adspot"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    storyboard_dir = out_dir / "storyboards"
    wan_dir = out_dir / "wan21_bundle"
    wan_dir.mkdir(parents=True, exist_ok=True)

    print("=== Dynamic Brand Placement & Iterative 30s Video Analyzer (Gemma 26B -> Wan 2.1) ===")
    meta = probe_video(video_path, ffprobe_bin)
    print(
        f"[1/5] Video: {video_path.name} | Duration: {fmt_ts(meta.duration)} ({meta.duration:.2f}s) | "
        f"{meta.width}x{meta.height} @ {meta.fps}fps | Audio: {meta.has_audio}"
    )
    if brand_request:
        print(f"      Brand Request: \"{brand_request}\"")

    client = LMStudioClient(base_url=args.lm_studio_url, timeout=args.timeout)
    gemma_id, gemma_has_vision, helper_id, raw_model_meta = client.resolve_gemma_and_vision(
        requested_model=args.model,
        vision_helper=args.vision_helper,
    )
    vision_mode = (
        "direct_vlm"
        if gemma_has_vision
        else (f"hybrid_vlm_helper ({helper_id})" if helper_id else "rich_scene_telemetry (zero_vram_swap)")
    )
    print(
        f"[2/5] LM Studio Model: {gemma_id} (state={raw_model_meta.get('state', 'unknown')}, "
        f"type={raw_model_meta.get('type', 'llm')}) | Mode: {vision_mode}"
    )

    print("[3/5] Segmenting continuous scenes, speech/silence profile, and visual stability...")
    audio_bins, silences = analyze_audio_timeline(video_path, meta, ffmpeg_bin)
    cuts = detect_scene_cuts(video_path, ffmpeg_bin)
    subtitles = extract_subtitles(video_path, meta, ffmpeg_bin)
    interval = choose_sample_interval(meta.duration)
    visual_samples = sample_visual_timeline(
        video_path=video_path,
        ffmpeg_bin=ffmpeg_bin,
        interval_sec=interval,
        keep_thumbs=True,
    )
    scenes = build_continuous_scenes(meta, cuts, visual_samples, audio_bins, subtitles)
    candidates = build_candidate_spots(meta, cuts, silences, audio_bins, visual_samples, subtitles)
    print(
        f"      Found {len(scenes)} continuous scene(s), {len(cuts)} shot cuts, "
        f"{len(silences)} speech pauses, and {len(visual_samples)} sampled frames."
    )

    print("[4/5] Selecting optimal scene, spatial placement region, and VACE prompts with Gemma 26B...")
    decision = run_gemma_brand_placement_director(
        client=client,
        gemma_model=gemma_id,
        gemma_has_vision=gemma_has_vision,
        vlm_helper=helper_id,
        meta=meta,
        video_path=video_path,
        ffmpeg_bin=ffmpeg_bin,
        scenes=scenes,
        candidates=candidates,
        visual_samples=visual_samples,
        silences=silences,
        cuts=cuts,
        storyboard_dir=storyboard_dir,
        brand_request=brand_request,
        adspot_duration_arg=args.adspot_duration,
        chunk_size=args.chunk_size,
        reasoning_effort=args.reasoning,
    )

    span_start, span_end, span_strategy = resolve_adspot_span(
        gemma_start=float(decision.get("adspot_start_sec", 0.0)),
        gemma_end=float(decision.get("adspot_end_sec", min(meta.duration, args.chunk_size))),
        video_duration=meta.duration,
        adspot_duration_arg=args.adspot_duration,
        chunk_size=args.chunk_size,
        max_auto_duration=args.max_auto_duration,
        scenes=scenes,
    )
    total_adspot_dur = round(span_end - span_start, 3)
    chunks_bounds = slice_span_into_iterative_chunks(
        span_start=span_start,
        span_end=span_end,
        chunk_size=args.chunk_size,
    )

    bbox_norm = sanitize_bbox(decision.get("mask_bbox_norm"))
    target_subject = str(decision.get("target_surface_or_subject") or "desk / foreground surface")
    placement_cat = str(decision.get("placement_category") or "surface_object")
    vace_prompt = str(decision.get("wan21_vace_inpaint_prompt") or brand_request)
    flf_prompt = str(decision.get("wan21_flf2v_bridge_prompt") or vace_prompt)
    cont_guide = str(decision.get("wan21_chunk_continuity_guide") or "")
    neg_prompt = str(
        decision.get("wan21_negative_prompt")
        or "floating object, flickering logo, warped geometry, mismatched lighting, blurry, watermark"
    )

    wan_w, wan_h = compute_wan21_resolution(meta.width, meta.height, tier=args.wan_tier)

    print(
        f"[5/5] Exporting {total_adspot_dur:.1f}s ad-spot [{fmt_ts(span_start)} -> {fmt_ts(span_end)}] "
        f"as {len(chunks_bounds)} chained {args.chunk_size:.0f}s chunk(s)..."
    )
    chunk_manifests = export_iterative_30s_chunks(
        ffmpeg_bin=ffmpeg_bin,
        video_path=video_path,
        meta=meta,
        chunks_bounds=chunks_bounds,
        out_dir=out_dir,
        wan_w=wan_w,
        wan_h=wan_h,
        wan_tier=args.wan_tier,
        bbox_norm=bbox_norm,
        target_subject=target_subject,
        placement_category=placement_cat,
        brand_request=brand_request,
        vace_prompt=vace_prompt,
        continuity_guide=cont_guide,
        negative_prompt=neg_prompt,
        brand_image_path=args.brand_image,
        fast_copy=args.fast_copy,
    )

    # Export full ad-spot reference clip + top-level convenience first-30s clip & cutaway bundle
    full_adspot_mp4 = extract_video_clip(
        ffmpeg_bin, video_path, span_start, total_adspot_dur, out_dir / "full_adspot_source.mp4", fast_copy=args.fast_copy
    )
    first_chunk_mp4 = Path(chunk_manifests[0]["wan21_vace_inputs"]["control_video"])
    selected_30s_mp4 = out_dir / f"selected_{int(round(args.chunk_size))}s.mp4"
    shutil.copy2(first_chunk_mp4, selected_30s_mp4)

    # Cutaway compatibility files in `wan21_bundle/`
    ad_cut_ts = float(decision.get("ad_insertion_cut_sec", span_start))
    ad_cut_ts = max(span_start, min(span_end, ad_cut_ts))
    first_png = extract_single_frame(ffmpeg_bin, video_path, max(0.0, ad_cut_ts - 0.05), wan_dir / "first_frame_before_ad.png")
    last_png = extract_single_frame(ffmpeg_bin, video_path, min(meta.duration - 0.04, span_end), wan_dir / "last_frame_after_ad.png")
    first_wan_png = save_wan21_resized_frame(first_png, wan_dir / "first_frame_wan21.png", wan_w, wan_h)
    last_wan_png = save_wan21_resized_frame(last_png, wan_dir / "last_frame_wan21.png", wan_w, wan_h)

    c0_start, c0_end = chunks_bounds[0]
    mid_cut = ad_cut_ts if (c0_start + 0.3 <= ad_cut_ts <= c0_end - 0.3) else 0.5 * (c0_start + c0_end)
    pre_clip_path = wan_dir / "pre_ad_clip.mp4"
    post_clip_path = wan_dir / "post_ad_clip.mp4"
    if mid_cut - c0_start >= 0.15:
        extract_video_clip(ffmpeg_bin, video_path, c0_start, mid_cut - c0_start, pre_clip_path)
    if c0_end - mid_cut >= 0.15:
        extract_video_clip(ffmpeg_bin, video_path, mid_cut, c0_end - mid_cut, post_clip_path)

    wan_prompt_payload = {
        "recommended_wan21_variant": "Wan2.1-VACE-1.3B (fits 16GB GPU) or Wan2.1-VACE-14B (quantized via ComfyUI / Wan2GP)",
        "brand_request": brand_request or "In-scene brand customization",
        "placement_category": placement_cat,
        "sam2_tracking_target": target_subject,
        "mask_bbox_norm": bbox_norm,
        "target_wan21_resolution": {"width": wan_w, "height": wan_h, "tier": args.wan_tier},
        "vace_inpaint_prompt": vace_prompt,
        "flf2v_bridge_prompt": flf_prompt,
        "chunk_continuity_guide": cont_guide,
        "negative_prompt": neg_prompt,
    }
    wan_prompt_path = wan_dir / "wan21_prompt.json"
    wan_prompt_path.write_text(json.dumps(wan_prompt_payload, indent=2), encoding="utf-8")

    elapsed = round(time.time() - t_begin, 2)
    conf_raw = int(decision.get("confidence_score") or 90)
    conf_score = conf_raw if conf_raw > 1 else 90

    report = {
        "video_metadata": dataclasses.asdict(meta),
        "brand_customization": {
            "brand_request": brand_request,
            "brand_reference_image": str(Path(args.brand_image).resolve()) if args.brand_image else "",
            "placement_category": placement_cat,
            "target_surface_or_subject": target_subject,
            "mask_bbox_norm": bbox_norm,
        },
        "lm_studio": {
            "base_url": client.base_url,
            "gemma_model": gemma_id,
            "vision_mode": vision_mode,
            "elapsed_seconds": elapsed,
        },
        "adspot_span": {
            "selected_scene_id": decision.get("selected_scene_id", 1),
            "start_sec": span_start,
            "end_sec": span_end,
            "start_timecode": fmt_ts_ffmpeg(span_start),
            "end_timecode": fmt_ts_ffmpeg(span_end),
            "total_duration_sec": total_adspot_dur,
            "span_strategy": span_strategy,
            "chunk_size_sec": args.chunk_size,
            "num_chunks": len(chunk_manifests),
            "confidence_score": conf_score,
            "editorial_reasoning": decision.get("editorial_reasoning", ""),
            "runner_up_spots": decision.get("runner_up_spots", []),
        },
        "ad_spot": {
            "ad_insertion_timestamp_sec": round(mid_cut, 3),
            "ad_insertion_timecode": fmt_ts_ffmpeg(mid_cut),
            "confidence_score": conf_score,
            "editorial_reasoning": decision.get("editorial_reasoning", ""),
        },
        "iterative_30s_chunks": chunk_manifests,
        "wan21_integration": wan_prompt_payload,
        "outputs": {
            "full_adspot_source_mp4": str(full_adspot_mp4),
            "first_30s_clip_mp4": str(selected_30s_mp4),
            "chunks_dir": str(out_dir / "chunks"),
            "first_chunk_placement_preview_jpg": chunk_manifests[0]["placement_preview_jpg"],
            "first_chunk_vace_mask_png": chunk_manifests[0]["wan21_vace_inputs"]["static_vace_mask_png"],
            "storyboards_dir": str(storyboard_dir),
            "wan21_first_frame_mod16": str(first_wan_png),
            "wan21_last_frame_mod16": str(last_wan_png),
            "wan21_pre_ad_clip": str(pre_clip_path) if pre_clip_path.exists() else "",
            "wan21_post_ad_clip": str(post_clip_path) if post_clip_path.exists() else "",
            "wan21_prompt_json": str(wan_prompt_path),
        },
    }

    report_path = out_dir / "adspot_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n=== Brand Placement Analysis Complete ===")
    print(f"  Brand Request          : {brand_request or '(general ad-spot)'}")
    print(f"  Placement Target       : {target_subject} ({placement_cat}) @ bbox={bbox_norm}")
    print(
        f"  Full Ad-Spot Span      : {fmt_ts_ffmpeg(span_start)} -> {fmt_ts_ffmpeg(span_end)} "
        f"({total_adspot_dur:.1f}s total)"
    )
    print(
        f"  Iterative {args.chunk_size:.0f}s Chunks   : {len(chunk_manifests)} chunk(s) -> "
        + ", ".join(f"{c['chunk_id']} ({c['duration_sec']:.1f}s)" for c in chunk_manifests)
    )
    print(f"  Gemma 26B Reasoning    : {decision.get('editorial_reasoning', '')}")
    print(f"  Placement Preview      : {chunk_manifests[0]['placement_preview_jpg']}")
    print(f"  Chunks Folder          : {out_dir / 'chunks'}")
    print(f"  Full JSON Report       : {report_path}")
    return report_path


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=(
            "Analyze short or long videos with local Gemma 26B on LM Studio for custom brand "
            "product/logo placement, slice >30s ad-spots into iterative 30s chunks, and prepare "
            "Wan 2.1 VACE masks, prompts, and audio-preserving re-stitching."
        )
    )
    p.add_argument("video", nargs="?", help="Path to input video file (.mp4, .mkv, .mov, .webm)")
    p.add_argument(
        "--brand-request",
        default="",
        help=(
            "What the brand wants customized in the video, e.g. "
            "'Put a frosty red cola can on the right side of the wooden desk' or "
            "'Place a white geometric brand logo on the speaker shirt chest'"
        ),
    )
    p.add_argument(
        "--ad-brief",
        default="",
        help="Alias for --brand-request",
    )
    p.add_argument(
        "--brand-image",
        default="",
        help="Optional path to the brand's product/logo PNG reference image for Wan 2.1 VACE Reference-to-Video",
    )
    p.add_argument(
        "--adspot-duration",
        default="auto",
        help=(
            "Total duration of the ad-spot in seconds, or 'auto' to cover the full continuous "
            "matching scene (can be <30s, 30s, or >30s like 75, 90, 120 — automatically sliced "
            "into iterative --chunk-size 30s batches!)"
        ),
    )
    p.add_argument(
        "--chunk-size",
        "--duration",
        dest="chunk_size",
        type=float,
        default=30.0,
        help="Iterative batch clip length in seconds (default: 30.0 — repeats 30s again and again until ad-spot is done)",
    )
    p.add_argument(
        "--max-auto-duration",
        type=float,
        default=180.0,
        help="Safety cap in seconds when --adspot-duration=auto on very long uncut shots (default: 180.0)",
    )
    p.add_argument(
        "--lm-studio-url",
        default=os.environ.get("LM_STUDIO_URL", "http://127.0.0.1:1234"),
        help="LM Studio local server URL (default: http://127.0.0.1:1234)",
    )
    p.add_argument(
        "--model",
        default="auto",
        help="LM Studio model ID (default: 'auto' prefers loaded Gemma 26B)",
    )
    p.add_argument(
        "--vision-helper",
        default="none",
        help=(
            "Optional LM Studio VLM helper when Gemma GGUF has no mmproj vision "
            "('none' for zero-swap telemetry, 'auto' for installed VLM e.g. qwen/qwen3-vl-8b, or model ID)"
        ),
    )
    p.add_argument(
        "--wan-tier",
        choices=["720p", "480p"],
        default="720p",
        help="Target Wan 2.1 mod-16 resolution tier (default: 720p -> 1280x720 / 720x1280)",
    )
    p.add_argument(
        "--reasoning",
        choices=["none", "low", "medium", "high"],
        default="none",
        help="Gemma 4 thinking effort ('none' = fast ~15-40s grammar-structured JSON; 'low'/'high' = extended <think>)",
    )
    p.add_argument("--output-dir", default="", help="Custom output folder")
    p.add_argument("--fast-copy", action="store_true", help="Use FFmpeg stream copy (-c copy) for source chunks")
    p.add_argument("--timeout", type=int, default=300, help="LM Studio HTTP timeout in seconds")

    # Post-Wan 2.1 multi-chunk audio-preserving replacer + cutaway stitcher
    p.add_argument(
        "--replace-chunks",
        nargs="?",
        const="DEFAULT",
        default="",
        help=(
            "Re-stitch all Wan 2.1 VACE edited 30s chunks back into the full video while preserving "
            "original speech/lip-sync audio! Pass a folder/comma-list of edited .mp4s, or omit value to "
            "read `wan21_edited_chunk.mp4` from each chunk folder."
        ),
    )
    p.add_argument(
        "--stitch-ad",
        default="",
        help="Alternative cut-away mode: insert a standalone Wan 2.1 clip at the cut point",
    )
    p.add_argument(
        "--from-report",
        default="",
        help="Path to adspot_report.json when using --replace-chunks or --stitch-ad",
    )
    p.add_argument(
        "--stitch-full",
        action="store_true",
        help="When using --stitch-ad, insert into the full original video",
    )
    return p


def main() -> int:
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass

    parser = build_arg_parser()
    args = parser.parse_args()

    if args.replace_chunks:
        if not args.from_report:
            parser.error("--replace-chunks requires --from-report <path/to/adspot_report.json>")
        arg_val = "" if args.replace_chunks == "DEFAULT" else args.replace_chunks
        out_vid = replace_edited_chunks_into_video(
            report_json_path=Path(args.from_report).resolve(),
            edited_chunks_arg=arg_val,
        )
        print(f"Customized full video (with original audio preserved) saved to: {out_vid}")
        return 0

    if args.stitch_ad:
        if not args.from_report:
            parser.error("--stitch-ad requires --from-report <path/to/adspot_report.json>")
        stitched = stitch_cutaway_wan21_ad(
            report_json_path=Path(args.from_report).resolve(),
            wan_ad_video_path=Path(args.stitch_ad).resolve(),
            into_full_video=args.stitch_full,
        )
        print(f"Stitched Wan 2.1 ad video saved to: {stitched}")
        return 0

    if not args.video:
        parser.error("Please provide an input video path (or use --replace-chunks / --stitch-ad).")

    analyze_video_pipeline(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
