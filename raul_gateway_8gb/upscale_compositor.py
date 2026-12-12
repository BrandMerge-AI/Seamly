"""
Row 5: Real-ESRGAN 2x + Alpha-Masked Differential 1080p Compositor + FFmpeg
(`raul_gateway_8gb/upscale_compositor.py`)
===========================================================================

Key Visual Quality Trick for Live Hackathon Demos:
  Instead of replacing the entire 1080p frame with an upscaled 480p Wan 2.1 VACE
  output (which softens the creator's face and background details!), we:
    1. Upscale the 480p VACE output back to native host resolution (e.g. 1920x1080)
       using `realesrgan-ncnn-vulkan` (if installed on Raul's 8 GB laptop, ~1-2 GB
       VRAM) or crisp Lanczos + UnsharpMask detail enhancement.
    2. Alpha-composite ONLY the dilated & Gaussian-feathered masked region onto
       the ORIGINAL untouched native 1080p host frames!
       -> 90%+ of the screen stays 100% original crisp 1080p pixels with ZERO
          quality jump when the ad-spot starts or ends!
    3. Concatenate all `30s + 30s + ...` customized chunks across `[start..end]`
       and splice back into the full video with 100% original untouched audio!
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
from typing import List, Tuple

import numpy as np
from PIL import Image, ImageFilter


class DifferentialUpscaleCompositor:
    def __init__(self, realesrgan_bin: str = ""):
        self.realesrgan_bin = (
            realesrgan_bin
            or os.environ.get("REALESRGAN_BIN", "")
            or (shutil.which("realesrgan-ncnn-vulkan") or "")
        )

    def composite_vace_480p_onto_native_chunk(
        self,
        native_source_chunk_mp4: Path,
        vace_edited_480p_mp4: Path,
        mask_480p_mp4: Path,
        out_native_edited_chunk_mp4: Path,
        native_w: int,
        native_h: int,
        native_fps: float,
    ) -> Tuple[Path, str]:
        """
        Upscale 480p VACE chunk -> native WxH @ native_fps and alpha-blend ONLY
        the feathered mask region onto the untouched native-resolution frames!
        """
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        out_native_edited_chunk_mp4.parent.mkdir(parents=True, exist_ok=True)
        work_dir = out_native_edited_chunk_mp4.parent / "_upscale_tmp"
        work_dir.mkdir(parents=True, exist_ok=True)

        upscaled_vace_mp4 = work_dir / "vace_upscaled.mp4"
        upscale_engine = "lanczos_unsharp_differential_1080p"

        if self.realesrgan_bin and Path(self.realesrgan_bin).exists():
            try:
                self._upscale_with_realesrgan_cli(
                    vace_edited_480p_mp4, upscaled_vace_mp4, native_w, native_h, native_fps
                )
                upscale_engine = "realesrgan_2x_differential_1080p"
            except Exception as exc:
                print(f"[Real-ESRGAN] Fallback to FFmpeg Lanczos+Unsharp ({exc})")

        if not upscaled_vace_mp4.exists():
            # High-detail Lanczos + subtle luma unsharp filter + FPS retiming to match native host video
            vf_up = (
                f"fps={native_fps:.3f},scale={native_w}:{native_h}:flags=lanczos,"
                "unsharp=5:5:0.65:5:5:0.0,format=yuv420p"
            )
            subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-v", "error",
                    "-i", str(vace_edited_480p_mp4),
                    "-an", "-vf", vf_up,
                    "-c:v", "libx264", "-preset", "fast", "-crf", "17",
                    str(upscaled_vace_mp4),
                ],
                check=True,
            )

        # Alpha-Masked Differential Composite in a single hardware-fast FFmpeg filtergraph:
        #   [0:v] = untouched native 1080p host chunk
        #   [1:v] = upscaled VACE chunk
        #   [2:v] = dilated + feathered mask upscaled to native WxH
        #   alphamerge + overlay -> keeps 100% native 1080p pixels everywhere outside the mask!
        fc = (
            f"[0:v]scale={native_w}:{native_h},setsar=1,format=rgba[base];"
            f"[1:v]scale={native_w}:{native_h},setsar=1,format=rgba[edit];"
            f"[2:v]fps={native_fps:.3f},scale={native_w}:{native_h}:flags=bilinear,"
            "gblur=sigma=8,format=gray[alpha];"
            "[edit][alpha]alphamerge[masked_edit];"
            "[base][masked_edit]overlay=0:0:shortest=1,format=yuv420p[outv]"
        )
        subprocess.run(
            [
                ffmpeg, "-y", "-hide_banner", "-v", "error",
                "-i", str(native_source_chunk_mp4),
                "-i", str(upscaled_vace_mp4),
                "-i", str(mask_480p_mp4),
                "-filter_complex", fc,
                "-map", "[outv]",
                "-c:v", "libx264", "-preset", "fast", "-crf", "17",
                str(out_native_edited_chunk_mp4),
            ],
            check=True,
        )
        shutil.rmtree(work_dir, ignore_errors=True)
        return out_native_edited_chunk_mp4, upscale_engine

    def _upscale_with_realesrgan_cli(
        self, src_mp4: Path, dst_mp4: Path, target_w: int, target_h: int, target_fps: float
    ) -> None:
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        in_dir = dst_mp4.parent / "_esr_in"
        out_dir = dst_mp4.parent / "_esr_out"
        in_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-v", "error", "-i", str(src_mp4), str(in_dir / "%05d.png")],
            check=True,
        )
        subprocess.run(
            [self.realesrgan_bin, "-i", str(in_dir), "-o", str(out_dir), "-n", "realesrgan-x4plus", "-s", "2"],
            check=True,
        )
        subprocess.run(
            [
                ffmpeg, "-y", "-hide_banner", "-v", "error",
                "-framerate", "16", "-i", str(out_dir / "%05d.png"),
                "-vf", f"fps={target_fps:.3f},scale={target_w}:{target_h}:flags=lanczos,format=yuv420p",
                "-c:v", "libx264", "-preset", "fast", "-crf", "17",
                str(dst_mp4),
            ],
            check=True,
        )

    @staticmethod
    def splice_chunks_with_original_audio(
        original_full_video: Path,
        span_start_sec: float,
        span_end_sec: float,
        edited_native_chunks: List[Tuple[Path, float]],
        out_full_video: Path,
        width: int,
        height: int,
        fps: float,
        total_duration: float,
        has_audio: bool,
    ) -> Path:
        """Splice `[0..span_start] + [edited_chunks...] + [span_end..end]` + 100% original audio!"""
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        out_full_video.parent.mkdir(parents=True, exist_ok=True)
        tmp_dir = out_full_video.parent / "_splice_tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)

        vf_norm = f"scale={width}:{height},setsar=1,fps={fps:.3f},format=yuv420p"
        segs: List[Path] = []

        if span_start_sec >= 0.08:
            pre = tmp_dir / "00_pre.mp4"
            subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-v", "error",
                    "-ss", "0.000", "-i", str(original_full_video), "-t", f"{span_start_sec:.3f}",
                    "-an", "-vf", vf_norm, "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                    str(pre),
                ],
                check=True,
            )
            segs.append(pre)

        for idx, (c_path, c_dur) in enumerate(edited_native_chunks, start=1):
            norm_c = tmp_dir / f"{idx:02d}_chunk.mp4"
            subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-v", "error",
                    "-i", str(c_path), "-t", f"{c_dur:.3f}",
                    "-an", "-vf", vf_norm, "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                    str(norm_c),
                ],
                check=True,
            )
            segs.append(norm_c)

        rem = total_duration - span_end_sec
        if rem >= 0.08:
            post = tmp_dir / "99_post.mp4"
            subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-v", "error",
                    "-ss", f"{span_end_sec:.3f}", "-i", str(original_full_video), "-t", f"{rem:.3f}",
                    "-an", "-vf", vf_norm, "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                    str(post),
                ],
                check=True,
            )
            segs.append(post)

        inputs: List[str] = []
        labels: List[str] = []
        for i, s in enumerate(segs):
            inputs += ["-i", str(s)]
            labels.append(f"[{i}:v:0]")

        fc = f"{''.join(labels)}concat=n={len(segs)}:v=1:a=0[outv]"
        if has_audio:
            aud_idx = len(segs)
            inputs += ["-i", str(original_full_video)]
            cmd = [
                ffmpeg, "-y", "-hide_banner", "-v", "error",
                *inputs, "-filter_complex", fc,
                "-map", "[outv]", "-map", f"{aud_idx}:a:0",
                "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
                str(out_full_video),
            ]
        else:
            cmd = [
                ffmpeg, "-y", "-hide_banner", "-v", "error",
                *inputs, "-filter_complex", fc, "-map", "[outv]",
                "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-movflags", "+faststart",
                str(out_full_video),
            ]
        subprocess.run(cmd, check=True)
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return out_full_video
