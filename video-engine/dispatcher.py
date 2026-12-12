"""Runs GPU models one at a time, each in its own venv/process, so 8GB of VRAM is fully freed
between stages (a process exiting is the only reliable way to release CUDA memory).

Layout (gitignored):
    video-engine/envs/venv_sam2, venv_cotracker, venv_esrgan   one venv per model
    video-engine/bin/rife-ncnn-vulkan(.exe)                    RIFE binary + its model folder
"""
import asyncio
import os
import subprocess
from pathlib import Path

ENGINE = Path(__file__).resolve().parent
ENVS, BIN = ENGINE / "envs", ENGINE / "bin"
GPU_LOCK = asyncio.Lock()  # one model on the GPU at a time, across all jobs in this process


def venv_python(venv: str) -> Path:
    exe = ENVS / venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not exe.exists():
        raise FileNotFoundError(f"{exe} missing: create the venv with `uv venv {ENVS / venv}` and install the model")
    return exe


async def run_gpu(cmd: list[str], timeout: float | None = 1800) -> subprocess.CompletedProcess:
    """Run one GPU stage to completion while holding the GPU lock."""
    async with GPU_LOCK:
        p = await asyncio.to_thread(subprocess.run, [str(c) for c in cmd],
                                    capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError(f"{Path(cmd[0]).name} failed ({p.returncode}):\n{p.stderr[-2000:]}")
    return p


async def run_in_venv(venv: str, script: str | Path, *args) -> subprocess.CompletedProcess:
    """e.g. await run_in_venv("venv_sam2", "models/sam2_track.py", proxy, "--out", masks_dir)"""
    return await run_gpu([venv_python(venv), script, *args])


async def run_rife(in_dir: str | Path, out_dir: str | Path, n_frames: int) -> subprocess.CompletedProcess:
    """Interpolate a folder of PNG frames to exactly n_frames (rife-ncnn-vulkan -n)."""
    exe = BIN / ("rife-ncnn-vulkan.exe" if os.name == "nt" else "rife-ncnn-vulkan")
    if not exe.exists():
        raise FileNotFoundError(f"{exe} missing: download rife-ncnn-vulkan into {BIN}")
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    return await run_gpu([exe, "-i", in_dir, "-o", out_dir, "-n", n_frames])
