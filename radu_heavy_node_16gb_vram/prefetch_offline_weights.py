#!/usr/bin/env python3
"""
1-Click Offline Companion Prefetcher for `Wan2.1_14B_VACE-Q4_K_S.gguf`
======================================================================

IMPORTANT FOR HACKATHON VENUE WITH BAD WI-FI:
Your `D:\\LLM AI Models\\QuantStack\\Wan2.1_14B_VACE-GGUF\\Wan2.1_14B_VACE-Q4_K_S.gguf`
(10.06 GB) contains the quantized 14B 3D Diffusion Transformer backbone.
To run completely OFFLINE (`local_files_only=True`) at the hackathon without any
internet connection, Wan 2.1 VACE also needs 3 small companion components saved
to `D:\\LLM AI Models\\Wan21_VACE_Companion`:

  1. `vae/` (~508 MB) from `Wan-AI/Wan2.1-VACE-14B-diffusers`
  2. `umt5-xxl-encoder-Q4_K_S.gguf` (~3.1 GB quantized text encoder instead of 22 GB!)
  3. `tokenizer/`, `scheduler/`, and `transformer_config_14b/config.json` (~5 MB)

Run this ONCE while you still have decent internet (using your existing CUDA PyTorch
venv for this project, e.g. `.venv` in the repo root):

  uv venv .venv && uv pip install --python .venv torch --index-url https://download.pytorch.org/whl/cu128
  uv pip install --python .venv -r requirements_heavy_16gb.txt
  .venv\\Scripts\\python.exe radu_heavy_node_16gb_vram/prefetch_offline_weights.py
"""

from __future__ import annotations

from pathlib import Path
import shutil

from huggingface_hub import hf_hub_download, snapshot_download


DEST = Path(r"D:\LLM AI Models\Wan21_VACE_Companion")
GGUF_PATH = Path(r"D:\LLM AI Models\QuantStack\Wan2.1_14B_VACE-GGUF\Wan2.1_14B_VACE-Q4_K_S.gguf")


def main() -> None:
    print("=== Prefetching Wan 2.1 VACE Companion Weights for 100% Offline Hackathon Use ===")
    if GGUF_PATH.exists():
        print(f"[OK] Found 14B VACE DiT GGUF ({GGUF_PATH.stat().st_size / (1024**3):.2f} GB): {GGUF_PATH}")
    else:
        print(f"[!] Warning: Expected GGUF not at {GGUF_PATH}; set --wan-model-path when launching server.py")

    DEST.mkdir(parents=True, exist_ok=True)
    hub_repo = "Wan-AI/Wan2.1-VACE-14B-diffusers"

    print("[1/4] Downloading Wan 2.1 3D Causal VAE + Tokenizer + Scheduler + Config (~515 MB)...")
    snapshot_download(
        repo_id=hub_repo,
        local_dir=str(DEST / "_hub_subfolders"),
        allow_patterns=[
            "vae/*",
            "tokenizer/*",
            "scheduler/*",
            "transformer/config.json",
        ],
    )
    for sub in ("vae", "tokenizer", "scheduler"):
        src = DEST / "_hub_subfolders" / sub
        dst = DEST / sub
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)

    t_cfg_dst = DEST / "transformer_config_14b"
    t_cfg_dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(DEST / "_hub_subfolders" / "transformer" / "config.json", t_cfg_dst / "config.json")
    shutil.rmtree(DEST / "_hub_subfolders", ignore_errors=True)

    print("[2/4] Downloading Quantized UMT5-XXL Text Encoder Q4_K_S (~3.1 GB instead of 22 GB)...")
    hf_hub_download(
        repo_id="city96/umt5-xxl-encoder-gguf",
        filename="umt5-xxl-encoder-Q4_K_S.gguf",
        local_dir=str(DEST),
    )

    print("[3/4] Caching UMT5 config JSON (~4 KB)...")
    umt5_cfg_dir = DEST / "text_encoder_config"
    snapshot_download(
        repo_id="google/umt5-xxl",
        local_dir=str(umt5_cfg_dir),
        allow_patterns=["config.json"],
    )

    print(f"\n[4/4] ALL OFFLINE WEIGHTS READY IN: {DEST}")
    print("You can now run `radu_heavy_node_16gb_vram/server.py` 100% OFFLINE with zero Wi-Fi at the hackathon!")


if __name__ == "__main__":
    main()
