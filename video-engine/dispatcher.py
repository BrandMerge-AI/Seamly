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


def gemini_api_key() -> str:
    return os.environ.get("GEMINI_API_KEY", "").strip()


GEMINI_API_KEY = gemini_api_key()
GEMINI_IMAGE_MODEL = os.environ.get("GEMINI_IMAGE_MODEL", "gemini-nano-banana-3")  # Nano Banana 3 (fallback: Nano Banana 2)
GEMINI_VIDEO_MODEL = os.environ.get("GEMINI_VIDEO_MODEL", "gemini-omni-1.2-flash")
GEMINI_DIRECTOR_MODEL = os.environ.get("GEMINI_DIRECTOR_MODEL", "gemini-4-neon")
OMNI_RESOLUTION = os.environ.get("OMNI_RESOLUTION", "720p").strip().lower()
OMNI_MAX_DURATION_SEC = int(os.environ.get("OMNI_MAX_DURATION_SEC", "300"))  # up to 5 minutes (300s)
OMNI_GEN_WINDOW_SEC = int(os.environ.get("OMNI_GEN_WINDOW_SEC", "15"))       # 15s max native Omni generation window
OMNI_EDIT_WINDOW_SEC = int(os.environ.get("OMNI_EDIT_WINDOW_SEC", "10"))     # 10s dual-keyframe bridge (or 15s single-anchor)
OMNI_CONCURRENCY = max(1, int(os.environ.get("OMNI_CONCURRENCY", "2")))      # parallel Omni window calls for long videos
# "auto": Omni 1.2 Flash generative video synthesis when GEMINI_API_KEY is set, else local optical-flow propagation
VIDEO_EDIT_BACKEND = os.environ.get("VIDEO_EDIT_BACKEND", "auto").strip().lower()
# "auto": Nano Banana when a Gemini key is configured, else local FLUX.2 klein; "gemini" / "local" force one
EDIT_BACKEND = os.environ.get("EDIT_BACKEND", "auto").strip().lower()


def image_edit_backend() -> str:
    key = gemini_api_key()
    if EDIT_BACKEND == "local" or (EDIT_BACKEND == "auto" and not key):
        return "flux2_klein_local"
    return f"gemini:{GEMINI_IMAGE_MODEL}"


def video_edit_backend() -> str:
    key = gemini_api_key()
    if VIDEO_EDIT_BACKEND == "propagate" or (VIDEO_EDIT_BACKEND == "auto" and not key):
        return "keyframe_propagate"
    return f"omni:{GEMINI_VIDEO_MODEL}"


async def _gemini_image_edit(image: str | Path, prompt: str, out: str | Path, refs: list[str]) -> str:
    """Nano Banana (Gemini image model) edit through the Gemini API -> out, same size as image."""
    import base64

    import httpx

    key = gemini_api_key()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not configured")

    def part(p) -> dict:
        ok, buf = cv2.imencode(".png", cv2.imread(str(p)))
        return {"inline_data": {"mime_type": "image/png", "data": base64.b64encode(buf.tobytes()).decode()}}

    text = prompt if not refs else (prompt + " The first image is the one to edit; the other images are references "
                                             "for how the result must look.")
    body = {"contents": [{"parts": [part(image), *[part(r) for r in refs], {"text": text}]}],
            "generationConfig": {"responseModalities": ["IMAGE"]}}
    models = [GEMINI_IMAGE_MODEL] + (["gemini-3.1-flash-image"] if GEMINI_IMAGE_MODEL != "gemini-3.1-flash-image" else [])
    last = ""
    async with httpx.AsyncClient(timeout=180) as client:
        for model in models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            for attempt in range(3):
                r = await client.post(url, headers={"x-goog-api-key": key}, json=body)
                if r.status_code == 200:
                    parts = [q for c in r.json().get("candidates", []) for q in (c.get("content") or {}).get("parts", [])]
                    img = next((q.get("inlineData") or q.get("inline_data") for q in parts
                                if "inlineData" in q or "inline_data" in q), None)
                    if img:
                        res = cv2.imdecode(np.frombuffer(base64.b64decode(img["data"]), np.uint8), cv2.IMREAD_COLOR)
                        h, w = cv2.imread(str(image)).shape[:2]
                        interp = cv2.INTER_AREA if res.shape[1] >= w else cv2.INTER_LANCZOS4
                        cv2.imwrite(str(out), cv2.resize(res, (w, h), interpolation=interp))
                        return str(out)
                    last = f"{model}: no image in the answer (refused or text-only): " + r.text[:300]
                else:
                    last = f"{model} HTTP {r.status_code}: {r.text[:300]}"
                    if r.status_code in (403, 404):
                        break  # try fallback model if available
                    if r.status_code not in (429, 500, 502, 503, 504):
                        break
                await asyncio.sleep(4 * (attempt + 1))
    raise RuntimeError(f"Gemini image edit failed: {last}")


async def image_edit(image: str | Path, prompt: str, out: str | Path, refs: list[str] | None = None,
                     seed: int = 0) -> str:
    """Instruction edit of one frame -> out (same size as image). Nano Banana via the Gemini API when configured
    (no GPU needed), falling back to the local FLUX.2 [klein] 4B worker (envs/venv_edit)."""
    if image_edit_backend().startswith("gemini"):
        try:
            return await _gemini_image_edit(image, prompt, out, list(refs or []))
        except Exception as e:
            if EDIT_BACKEND == "gemini" or not venv_python_exists("venv_edit"):
                raise
            print(f"[image_edit] {e}; falling back to local FLUX.2 klein")
    args = ["--image", image, "--prompt", prompt, "--out", out, "--seed", str(seed)]
    for r in refs or []:
        args += ["--ref", r]
    await run_in_venv("venv_edit", WORKERS / "run_image_edit.py", *args)
    return str(out)


def venv_python_exists(venv: str) -> bool:
    return (ENVS / venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")).exists()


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
