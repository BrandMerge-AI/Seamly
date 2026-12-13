"""Runs GPU models one at a time, each in its own venv/process, so 8GB of VRAM is fully freed
between stages (a process exiting is the only reliable way to release CUDA memory).

Layout (gitignored):
    engine/envs/venv_sam2, venv_cotracker, venv_esrgan   one venv per model
    engine/weights/                                       checkpoints the workers load
    engine/bin/rife-ncnn-vulkan/rife-ncnn-vulkan(.exe)    RIFE binary + rife-v4.6/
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


_GEMINI_KEY_VARS = ("GEMINI_API_KEY", "GEMINI_API_KEY_FALLBACK")
_retired_keys: set[str] = set()  # per process: a gateway restart tries the primary key again
_KEY_DEAD = re.compile(r"API_KEY_INVALID|API key expired|API key not valid|API_KEY_SERVICE_BLOCKED|billing|credits?\b|"
                       r"prepay|RESOURCE_EXHAUSTED|exceeded your current quota|HTTP 401|401 Unauthorized", re.I)


def gemini_api_key() -> str:
    """The first configured key not retired as expired/out of credit (GEMINI_API_KEY, then GEMINI_API_KEY_FALLBACK).
    When every key is retired the last one is still returned, so calls fail with Google's own message."""
    keys = [k for k in (os.environ.get(v, "").strip() for v in _GEMINI_KEY_VARS) if k]
    return next((k for k in keys if k not in _retired_keys), keys[-1] if keys else "")


def rotate_gemini_key(err: BaseException | str) -> bool:
    """Retire the active key if `err` says it is expired, invalid or out of quota; True if another key takes over."""
    key = gemini_api_key()
    if not key or not _KEY_DEAD.search(str(err)):
        return False
    _retired_keys.add(key)
    return gemini_api_key() != key


GEMINI_API_KEY = gemini_api_key()
GEMINI_IMAGE_MODEL = os.environ.get("GEMINI_IMAGE_MODEL", "gemini-nano-banana-3")  # Nano Banana 3 (fallback: 2.1 -> Pro -> 2)
GEMINI_IMAGE_SIZE = os.environ.get("GEMINI_IMAGE_SIZE", "2K").strip().upper()      # 1K, 2K, 4K, or AUTO
GEMINI_IMAGE_THINKING = os.environ.get("GEMINI_IMAGE_THINKING", "high").strip().lower()  # minimal, medium, high, or ""
GEMINI_VIDEO_MODEL = os.environ.get("GEMINI_VIDEO_MODEL", "gemini-omni-1.2-flash")
GEMINI_DIRECTOR_MODEL = os.environ.get("GEMINI_DIRECTOR_MODEL", "gemini-4-neon")
GEMINI_INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
GEMINI_FILES_URL = "https://generativelanguage.googleapis.com/v1beta/files"
GEMINI_API_REVISION = "2026-05-20"
OMNI_RESOLUTION = os.environ.get("OMNI_RESOLUTION", "720p").strip().lower()
OMNI_MAX_DURATION_SEC = int(os.environ.get("OMNI_MAX_DURATION_SEC", "300"))  # up to 5 minutes (300s)
OMNI_GEN_WINDOW_SEC = int(os.environ.get("OMNI_GEN_WINDOW_SEC", "15"))       # 15s max native Omni generation window
OMNI_EDIT_WINDOW_SEC = int(os.environ.get("OMNI_EDIT_WINDOW_SEC", "15"))     # 15s max direct video-edit window (10s for dual-key bridge)
OMNI_CONCURRENCY = max(1, int(os.environ.get("OMNI_CONCURRENCY", "2")))      # parallel Omni window calls for long videos
# "auto": Omni 1.2 Flash generative video synthesis when GEMINI_API_KEY is set, else local optical-flow propagation
VIDEO_EDIT_BACKEND = os.environ.get("VIDEO_EDIT_BACKEND", "auto").strip().lower()
# "auto": Nano Banana when a Gemini key is configured, else local FLUX.2 klein; "gemini" / "local" force one
EDIT_BACKEND = os.environ.get("EDIT_BACKEND", "auto").strip().lower()

_SUPPORTED_ASPECT_RATIOS: tuple[tuple[str, float], ...] = (
    ("1:1", 1.0),
    ("2:3", 2 / 3),
    ("3:2", 3 / 2),
    ("3:4", 3 / 4),
    ("4:3", 4 / 3),
    ("4:5", 4 / 5),
    ("5:4", 5 / 4),
    ("9:16", 9 / 16),
    ("16:9", 16 / 9),
    ("21:9", 21 / 9),
)
_VALID_IMAGE_SIZES = ("1K", "2K", "4K")
_VALID_THINKING_LEVELS = ("minimal", "medium", "high")


def closest_aspect_ratio(width: int, height: int) -> str:
    """Map an arbitrary video frame `(width, height)` to the closest Nano Banana `aspect_ratio`."""
    ratio = max(1, int(width)) / max(1, int(height))
    return min(_SUPPORTED_ASPECT_RATIOS, key=lambda kv: abs(kv[1] - ratio))[0]


def resolve_image_size(width: int, height: int, requested: str | None = None) -> str:
    """Resolve `1K`/`2K`/`4K` output resolution (default `2K` for crisp brand labels; `AUTO` scales with source)."""
    val = (requested or os.environ.get("GEMINI_IMAGE_SIZE", GEMINI_IMAGE_SIZE) or "2K").strip().upper()
    if val in _VALID_IMAGE_SIZES:
        return val
    side = max(int(width), int(height))
    if side > 2048:
        return "4K"
    if side >= 720:
        return "2K"
    return "1K"


def nano_banana_model_ladder(model_override: str | None = None) -> list[str]:
    """Ordered Nano Banana model priority: Nano Banana 3 -> Nano Banana 2.1 -> Nano Banana Pro -> Nano Banana 2."""
    primary = (model_override or os.environ.get("GEMINI_IMAGE_MODEL", GEMINI_IMAGE_MODEL) or "gemini-nano-banana-3").strip()
    out: list[str] = []
    for m in (primary, "gemini-nano-banana-3", "gemini-nano-banana-2.1", "gemini-3-pro-image", "gemini-3.1-flash-image"):
        if m and m not in out:
            out.append(m)
    return out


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


def _encode_png_part(path: str | Path, max_side: int = 2048) -> tuple[dict, tuple[int, int]]:
    """Encode an image on disk to an Interactions API `image` block, returning `(block, (orig_h, orig_w))`."""
    import base64

    im = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if im is None:
        raise ValueError(f"Unreadable image for Nano Banana: {path}")
    orig_h, orig_w = im.shape[:2]
    send = im
    if max_side and max(orig_h, orig_w) > max_side:
        scale = max_side / max(orig_h, orig_w)
        send = cv2.resize(im, (max(16, round(orig_w * scale)), max(16, round(orig_h * scale))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".png", send)
    if not ok:
        raise RuntimeError(f"PNG encode failed for {path}")
    return {
        "type": "image",
        "mime_type": "image/png",
        "data": base64.b64encode(buf.tobytes()).decode("ascii"),
    }, (orig_h, orig_w)


def _extract_interaction_image_blocks(data: dict) -> list[dict]:
    """Collect image content blocks from an Interactions API response (`steps` schema + legacy `outputs`)."""
    blocks: list[dict] = []
    for step in data.get("steps") or []:
        if step.get("type") in (None, "model_output"):
            for item in step.get("content") or []:
                if isinstance(item, dict) and item.get("type") == "image":
                    blocks.append(item)
    if not blocks:
        for item in data.get("outputs") or []:
            if isinstance(item, dict) and item.get("type") == "image":
                blocks.append(item)
    return blocks


def _extract_interaction_text(data: dict) -> str:
    """Collect model_output text from an Interactions API response for diagnostics."""
    parts: list[str] = []
    for step in data.get("steps") or []:
        if step.get("type") == "model_output":
            for item in step.get("content") or []:
                if isinstance(item, dict) and item.get("type") == "text" and item.get("text"):
                    parts.append(item["text"])
    if not parts:
        for item in data.get("outputs") or []:
            if isinstance(item, dict) and item.get("type") == "text" and item.get("text"):
                parts.append(item["text"])
    return " ".join(parts).strip()


async def gemini_image_edit(
    image: str | Path,
    prompt: str,
    out: str | Path,
    refs: list[str] | None = None,
    *,
    aspect_ratio: str | None = None,
    image_size: str | None = None,
    thinking_level: str | None = None,
    previous_interaction_id: str | None = None,
    model_override: str | None = None,
    video_uri: str | None = None,
    max_input_side: int = 2048,
) -> dict:
    """Full Nano Banana image edit via the Gemini Interactions API (`POST /v1beta/interactions`).

    Uses native `aspect_ratio`, high-resolution `image_size` (`2K`/`4K`), configurable `thinking_level`,
    multi-reference fusion (up to 14 images), optional `video_uri` context, and stateful multi-turn chaining
    via `previous_interaction_id`. Resizes the output cleanly to match `image`'s exact `(w, h)`.
    """
    import base64
    import time

    import httpx

    key = gemini_api_key()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not configured")

    target_part, (orig_h, orig_w) = _encode_png_part(image, max_side=max_input_side)
    ar = aspect_ratio or closest_aspect_ratio(orig_w, orig_h)
    sz = resolve_image_size(orig_w, orig_h, requested=image_size)
    raw_think = (os.environ.get("GEMINI_IMAGE_THINKING", GEMINI_IMAGE_THINKING) if thinking_level is None else thinking_level).strip().lower()
    think = raw_think if raw_think in _VALID_THINKING_LEVELS else ""

    clean_refs = [str(r) for r in (refs or []) if r and Path(r).exists()][:13]
    input_blocks: list[dict] = []
    if video_uri:
        input_blocks.append({"type": "video", "uri": video_uri, "mime_type": "video/mp4"})
    input_blocks.append(target_part)
    for rpath in clean_refs:
        rpart, _ = _encode_png_part(rpath, max_side=max_input_side)
        input_blocks.append(rpart)

    text = prompt.strip()
    if clean_refs and "first image" not in text.lower():
        text = (
            f"{text} The first image is the video frame to edit; the additional image(s) are visual references "
            "for the exact brand product, logo, typography, and placement."
        )
    input_blocks.append({"type": "text", "text": text})

    headers = {
        "x-goog-api-key": key,
        "Content-Type": "application/json",
        "Api-Revision": GEMINI_API_REVISION,
    }
    models = nano_banana_model_ladder(model_override)
    last = ""

    async with httpx.AsyncClient(timeout=httpx.Timeout(240.0, connect=20.0)) as client:
        for model in models:
            use_prev_id = previous_interaction_id if (previous_interaction_id and model == models[0]) else None
            use_think = think
            use_size = sz

            for attempt in range(4):
                rf: dict = {"type": "image", "aspect_ratio": ar}
                if use_size:
                    rf["image_size"] = use_size
                body: dict = {"model": model, "input": input_blocks, "response_format": rf}
                if use_think:
                    body["generation_config"] = {"thinking_level": use_think}
                if use_prev_id:
                    body["previous_interaction_id"] = use_prev_id

                try:
                    r = await client.post(GEMINI_INTERACTIONS_URL, headers=headers, json=body)
                except Exception as exc:
                    last = f"{model} network error: {exc}"
                    await asyncio.sleep(4 * (attempt + 1))
                    continue

                if r.status_code == 200:
                    data = r.json()
                    iid = data.get("id") or ""
                    status = (data.get("status") or "").lower()
                    poll_t0 = time.time()
                    while status in ("in_progress", "queued", "processing", "pending") and iid and time.time() - poll_t0 < 240:
                        await asyncio.sleep(2)
                        pr = await client.get(
                            f"{GEMINI_INTERACTIONS_URL}/{iid}",
                            headers={"x-goog-api-key": key, "Api-Revision": GEMINI_API_REVISION},
                        )
                        pr.raise_for_status()
                        data = pr.json()
                        status = (data.get("status") or "").lower()

                    if status == "failed":
                        last = f"{model} interaction {iid} failed: {json.dumps(data)[:400]}"
                        break

                    img_blocks = _extract_interaction_image_blocks(data)
                    if img_blocks:
                        blk = img_blocks[-1]
                        if blk.get("data"):
                            raw_bytes = base64.b64decode(blk["data"])
                        elif blk.get("uri"):
                            uri = blk["uri"]
                            dl = uri if ":download" in uri else f"{uri}:download?alt=media"
                            dr = await client.get(dl, headers={"x-goog-api-key": key}, follow_redirects=True)
                            dr.raise_for_status()
                            raw_bytes = dr.content
                        else:
                            raw_bytes = b""

                        if raw_bytes:
                            res = cv2.imdecode(np.frombuffer(raw_bytes, np.uint8), cv2.IMREAD_COLOR)
                            if res is not None:
                                interp = cv2.INTER_AREA if res.shape[1] >= orig_w else cv2.INTER_LANCZOS4
                                out_path = Path(out)
                                out_path.parent.mkdir(parents=True, exist_ok=True)
                                cv2.imwrite(str(out_path), cv2.resize(res, (orig_w, orig_h), interpolation=interp))
                                return {
                                    "path": str(out_path),
                                    "interaction_id": iid,
                                    "model": model,
                                    "aspect_ratio": ar,
                                    "image_size": use_size or "default",
                                    "usage": data.get("usage") or {},
                                }
                    txt_diag = _extract_interaction_text(data)
                    last = f"{model}: no image in response ({txt_diag[:300] or r.text[:300]})"
                    await asyncio.sleep(4 * (attempt + 1))
                    continue

                last = f"{model} HTTP {r.status_code}: {r.text[:400]}"
                if r.status_code == 400:
                    # Cleanly shed only an unsupported optional knob on this model without abandoning Interactions API
                    if use_prev_id:
                        use_prev_id = None
                        continue
                    if use_think:
                        use_think = ""
                        continue
                    if use_size:
                        use_size = ""
                        continue
                    break
                if r.status_code in (403, 404):
                    break  # move to next model in the Nano Banana ladder
                if r.status_code not in (429, 500, 502, 503, 504):
                    break
                await asyncio.sleep(4 * (attempt + 1))

    raise RuntimeError(f"Nano Banana Interactions API edit failed: {last}")


async def _gemini_image_edit(image: str | Path, prompt: str, out: str | Path, refs: list[str]) -> str:
    res = await gemini_image_edit(image, prompt, out, refs=refs)
    return res["path"]


async def image_edit(
    image: str | Path,
    prompt: str,
    out: str | Path,
    refs: list[str] | None = None,
    seed: int = 0,
    *,
    aspect_ratio: str | None = None,
    image_size: str | None = None,
    thinking_level: str | None = None,
    previous_interaction_id: str | None = None,
    video_uri: str | None = None,
) -> str:
    """Instruction edit of one frame -> out (same size as image). Full Nano Banana via the Gemini Interactions API
    when configured (no GPU needed), falling back to the local FLUX.2 [klein] 4B worker (envs/venv_edit)."""
    if image_edit_backend().startswith("gemini"):
        try:
            res = await gemini_image_edit(
                image,
                prompt,
                out,
                refs=list(refs or []),
                aspect_ratio=aspect_ratio,
                image_size=image_size,
                thinking_level=thinking_level,
                previous_interaction_id=previous_interaction_id,
                video_uri=video_uri,
            )
            return res["path"]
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
