"""
16 GB GPU VRAM Guard (`radu_heavy_node_16gb_vram/vram_guard.py`)
======================================================

Prevents CUDA Out-Of-Memory crashes on a 16 GB RTX 3080 Laptop GPU when running
both LM Studio (Gemma 4 26B ~15.3 GB or Qwen3-VL-8B ~5.5 GB) and Wan 2.1 VACE 1.3B
(~8.5 - 10.5 GB at 832x480).

Before Wan 2.1 VACE loads into PyTorch GPU memory, `ensure_vram_for_wan21()`
checks free VRAM via `nvidia-smi` and gracefully unloads active LM Studio models
via `lms unload --all` if free VRAM < threshold. When the next VLM request arrives
(e.g. Final QA), LM Studio's JIT loader reloads the VLM automatically.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import time
from typing import Dict


def query_gpu_vram_mb() -> Dict[str, int]:
    """Return {'total_mb': int, 'used_mb': int, 'free_mb': int} via nvidia-smi."""
    try:
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=memory.total,memory.used,memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0 and res.stdout.strip():
            first_line = res.stdout.strip().splitlines()[0]
            parts = [int(p.strip()) for p in first_line.split(",")]
            if len(parts) >= 3:
                return {"total_mb": parts[0], "used_mb": parts[1], "free_mb": parts[2]}
    except Exception:
        pass
    return {"total_mb": 16384, "used_mb": 0, "free_mb": 16384}


def _lms_bin() -> str:
    lms_bin = shutil.which("lms")
    if not lms_bin:
        candidate = Path.home() / ".lmstudio" / "bin" / "lms.exe"
        if candidate.exists():
            lms_bin = str(candidate)
    return lms_bin or ""


def load_lm_studio_model_on_gpu(
    model_id: str,
    context_length: int = 16384,
    base_url: str = "http://127.0.0.1:1234",
) -> bool:
    """Load one model fully on the GPU with a bounded context.

    LM Studio's JIT defaults loaded qwen3-vl-8b with a 131k context and pushed it onto the CPU,
    which made a single planning call exceed 4 minutes. Everything else is unloaded first so
    two models never share the 16 GB. Falls back to LM Studio's REST `/api/v1/models/load`
    when `lms.exe` is unavailable or cannot attach to the running GUI app.
    """
    lms_bin = _lms_bin()
    if lms_bin:
        # LMS_GPU_OFFLOAD: "max" (default, whole model on the GPU), "auto" (LM Studio decides the split), or a
        # ratio "0.0".."1.0". Models bigger than VRAM (e.g. a 35B at Q4, ~20 GB) need "auto" or a ratio.
        offload = os.environ.get("LMS_GPU_OFFLOAD", "max").strip().lower()
        attempts = [[] if offload == "auto" else ["--gpu", offload]]
        if offload == "max":
            attempts.append([])  # didn't fit fully: let LM Studio split it between GPU and CPU
        try:
            subprocess.run([lms_bin, "unload", "--all"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60)
            for gpu_args in attempts:
                proc = subprocess.run(
                    [lms_bin, "load", model_id, *gpu_args, "-c", str(context_length), "-y"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=600,  # a 20 GB GGUF takes a while from disk
                )
                if proc.returncode == 0:
                    return True
                print(f"[VRAM Guard] lms load {model_id} {' '.join(gpu_args) or '(auto offload)'} failed: "
                      f"{(proc.stderr or proc.stdout).strip()[-300:]}")
        except Exception:
            pass

    try:
        import requests  # type: ignore

        sess = requests.Session()
        sess.trust_env = False
        r = sess.post(
            f"{base_url.rstrip('/')}/api/v1/models/load",
            json={"model": model_id, "context_length": int(context_length)},
            timeout=120,
        )
        return r.status_code == 200
    except Exception:
        return False


def unload_lm_studio_models() -> bool:
    """Ask LM Studio CLI (`lms.exe`) to unload resident LLM/VLM weights from VRAM."""
    lms_bin = _lms_bin()
    if not lms_bin:
        return False

    try:
        proc = subprocess.run(
            [lms_bin, "unload", "--all"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        return proc.returncode == 0
    except Exception:
        return False


def ensure_vram_for_wan21(required_free_mb: int = 9200) -> Dict[str, int]:
    """Ensure enough GPU VRAM is free before starting Wan 2.1 VACE 1.3B diffusion."""
    stats = query_gpu_vram_mb()
    if stats["free_mb"] < required_free_mb:
        print(
            f"[VRAM Guard] Free VRAM is {stats['free_mb']} MB (< {required_free_mb} MB needed for Wan 2.1 VACE). "
            "Offloading LM Studio models..."
        )
        unload_lm_studio_models()
        time.sleep(1.5)  # allow WDDM/CUDA driver to release LM Studio's pages
        try:
            import torch  # type: ignore
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass
        stats = query_gpu_vram_mb()
        print(f"[VRAM Guard] Free VRAM after offload: {stats['free_mb']} MB")
    return stats
