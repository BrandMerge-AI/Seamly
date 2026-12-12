"""Runs GPU models one at a time, each in its own venv/process, so 8GB of VRAM is fully freed
between stages (a process exiting is the only reliable way to release CUDA memory).

Layout (gitignored):
    video-engine/envs/venv_sam2, venv_cotracker, venv_esrgan   one venv per model
    video-engine/weights/                                       checkpoints the workers load
    video-engine/bin/rife-ncnn-vulkan/rife-ncnn-vulkan(.exe)    RIFE binary + rife-v4.6/
Set USE_REAL_WORKERS=true (env or .env) to use these instead of the OpenCV/ffmpeg fallbacks.
"""
import asyncio
import json
import os
import re
import subprocess
import tempfile
from functools import cache
from pathlib import Path

import cv2
import numpy as np
from dotenv import load_dotenv

ENGINE = Path(__file__).resolve().parent
ENVS, WORKERS = ENGINE / "envs", ENGINE / "workers"
RIFE_DIR = ENGINE / "bin" / "rife-ncnn-vulkan"
RIFE_EXE = RIFE_DIR / ("rife-ncnn-vulkan.exe" if os.name == "nt" else "rife-ncnn-vulkan")
RIFE_MODEL = RIFE_DIR / "rife-v4.6"

load_dotenv(ENGINE.parent / ".env")
USE_REAL_WORKERS = os.environ.get("USE_REAL_WORKERS", "false").strip().lower() == "true"
GPU_LOCK = asyncio.Lock()  # one model on the GPU at a time, across all jobs in this process


def venv_python(venv: str) -> Path:
    exe = ENVS / venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not exe.exists():
        raise FileNotFoundError(f"{exe} missing: create the venv with `uv venv {ENVS / venv}` and install the model")
    return exe


GPU_STAGE_TIMEOUT = float(os.environ.get("GPU_STAGE_TIMEOUT_SEC", "7200"))  # long tier1 ranges track for minutes


async def run_gpu(cmd: list, timeout: float | None = GPU_STAGE_TIMEOUT) -> subprocess.CompletedProcess:
    """Run one GPU stage to completion while holding the GPU lock."""
    env = {**os.environ, "HF_HUB_DISABLE_SYMLINKS_WARNING": "1", "PYTHONIOENCODING": "utf-8"}
    async with GPU_LOCK:
        p = await asyncio.to_thread(subprocess.run, [str(c) for c in cmd], capture_output=True,
                                    text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)
    if p.returncode:
        raise RuntimeError(f"{Path(str(cmd[1] if len(cmd) > 1 else cmd[0])).name} failed ({p.returncode}):\n"
                           f"{(p.stderr or p.stdout)[-2000:]}")
    return p


async def run_in_venv(venv: str, script: str | Path, *args) -> subprocess.CompletedProcess:
    return await run_gpu([venv_python(venv), script, *args])


def _box_arg(box) -> str:
    return f"{box.x},{box.y},{box.w},{box.h}"


async def segment_sam2(clip: str, out_dir: str | Path, prompt: str = "", box=None) -> tuple[str, dict]:
    """GroundingDINO (unless box given) + SAM 2 on a proxy clip -> (mask_mp4, {"boxes": [...], ...})."""
    out_dir = Path(out_dir)
    mask, js = out_dir / "sam2_mask.mp4", out_dir / "sam2.json"
    args = ["--video", clip, "--out-mask", mask, "--out-json", js]
    args += ["--prompt", prompt] if prompt else []
    args += ["--box", _box_arg(box)] if box else []
    await run_in_venv("venv_sam2", WORKERS / "run_sam2.py", *args)
    return str(mask), json.loads(js.read_text())


async def track_cotracker(clip: str, box, out_json: str | Path) -> list[np.ndarray]:
    """CoTracker3 plane tracking on a proxy clip -> per-frame (4,2) corners in clip pixels."""
    await run_in_venv("venv_cotracker", WORKERS / "run_cotracker.py", "--video", clip, "--box", _box_arg(box),
                      "--out", out_json)
    return [np.float32(c) for c in json.loads(Path(out_json).read_text())["corners"]]


async def upscale_esrgan(in_dir: str | Path, out_dir: str | Path) -> subprocess.CompletedProcess:
    """Real-ESRGAN x2 (fp16) over a folder of PNG frames."""
    return await run_in_venv("venv_esrgan", WORKERS / "run_esrgan.py", "--in-dir", in_dir, "--out-dir", out_dir)


async def compute_person_and_depth(clip: str, out_dir: str | Path) -> tuple[list[np.ndarray], list[np.ndarray]]:
    """RVM person matting + Depth-Anything-V2-Small depth maps on a 720p proxy clip via venv_sam2."""
    npz = Path(out_dir) / "occlusion_maps.npz"
    await run_in_venv("venv_sam2", WORKERS / "run_occlusion.py", "--video", clip, "--out", npz)
    with np.load(npz) as data:
        person = [data["person"][i] for i in range(len(data["person"]))]
        depth = [data["depth"][i] for i in range(len(data["depth"]))]
    return person, depth


@cache
def rife_gpu_id() -> str | None:
    """Vulkan index of the NVIDIA GPU. On laptops device 0 is often the iGPU, which 'auto' may pick."""
    if gid := os.environ.get("RIFE_GPU"):
        return gid
    with tempfile.TemporaryDirectory() as d:
        for i in range(2):
            cv2.imwrite(f"{d}/{i}.png", np.zeros((64, 64, 3), np.uint8))
        p = subprocess.run([str(RIFE_EXE), "-v", "-0", f"{d}/0.png", "-1", f"{d}/1.png", "-o", f"{d}/o.png",
                            "-m", str(RIFE_MODEL)], capture_output=True, text=True, errors="replace")
    m = re.search(r"\[(\d+) NVIDIA", p.stderr + p.stdout)
    return m.group(1) if m else None  # no NVIDIA: let RIFE choose


async def run_rife(in_dir: str | Path, out_dir: str | Path, n_frames: int) -> subprocess.CompletedProcess:
    """Interpolate a folder of PNG frames to exactly n_frames with RIFE v4.6.

    Output frame i (named 00000001.png..) samples input time i * n_in / n_frames.
    """
    if not RIFE_EXE.exists():
        raise FileNotFoundError(f"{RIFE_EXE} missing: download rife-ncnn-vulkan into {RIFE_DIR}")
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    gpu = await asyncio.to_thread(rife_gpu_id)
    return await run_gpu([RIFE_EXE, "-i", in_dir, "-o", out_dir, "-n", n_frames, "-m", RIFE_MODEL,
                          *(["-g", gpu] if gpu else [])])
