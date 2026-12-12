"""
Row 4: Wan 2.1 VACE Chained Video Inpainting Runner (`radu_heavy_node_16gb_vram/vace_runner.py`)
======================================================================================

Pre-configured for the exact model downloaded on this machine:
  `D:\\LLM AI Models\\QuantStack\\Wan2.1_14B_VACE-GGUF\\Wan2.1_14B_VACE-Q4_K_S.gguf` (10.06 GB)
  (Also supports `Wan2.1-VACE-1.3B` GGUF or diffusers directories, ComfyUI `:8188`,
  and instant light-matched preview compositing.)

16 GB RTX 3080 + 32 GB System RAM Zero-OOM Engineering:
  1. Unloads resident LM Studio LLMs via `vram_guard.ensure_vram_for_wan21()` before
     loading the 10.06 GB 14B VACE GGUF transformer.
  2. Encodes `vace_prompt` and `negative_prompt` ONCE via quantized `UMT5-XXL`
     (`city96/umt5-xxl-encoder-gguf`, ~3.1 GB Q4_K_S instead of 22 GB fp32!) using
     official `WanVACEPipeline.encode_prompt`, caches the 8 MB prompt embeddings,
     and IMMEDIATELY deletes `UMT5-XXL` from RAM & VRAM (`0 MB` overhead during video
     denoising!).
  3. Loads `Wan2.1_14B_VACE-Q4_K_S.gguf` via `WanVACETransformer3DModel.from_single_file`
     + `GGUFQuantizationConfig(compute_dtype=torch.bfloat16)` + `AutoencoderKLWan`
     (`enable_tiling()` + `enable_slicing()`) + `UniPCMultistepScheduler(flow_shift=3.0)`.
  4. Uses `49-frame` (~3.06s @ 16fps) chained windows for `14B` (keeping peak VRAM
     safely at ~13.5 GB / 16 GB!) and `81-frame` (~5.06s @ 16fps) windows for `1.3B`,
     with 4-frame overlap cross-fading across every `30s + 30s + ...` ad-spot!
"""

from __future__ import annotations

import gc
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from radu_heavy_node_16gb_vram.vram_guard import ensure_vram_for_wan21


DEFAULT_LOCAL_DIFFUSERS_CANDIDATES: List[Path] = [
    Path(r"D:\LLM AI Models\Wan-AI\Wan2.1-VACE-1.3B-diffusers"),
    Path(r"D:\LLM AI Models\Wan-AI\Wan2.1-VACE-14B-diffusers"),
]
DEFAULT_LOCAL_GGUF_CANDIDATES: List[Path] = [
    Path(r"D:\LLM AI Models\QuantStack\Wan2.1_14B_VACE-GGUF\Wan2.1_14B_VACE-Q4_K_S.gguf"),
    Path(r"D:\LLM AI Models\Wan21_VACE_Companion\Wan2.1_14B_VACE-Q4_K_S.gguf"),
]
DEFAULT_COMPANION_CACHE_DIR = Path(r"D:\LLM AI Models\Wan21_VACE_Companion")


def auto_discover_wan_weights(explicit_path: str = "") -> Optional[Path]:
    if explicit_path:
        p = Path(explicit_path)
        if p.exists():
            return p
    env_p = os.environ.get("WAN_VACE_MODEL_PATH", "")
    if env_p and Path(env_p).exists():
        return Path(env_p)
    # Prefer self-contained diffusers directories (ship their own VAE, tokenizer & UMT5 text encoder)
    for cand in DEFAULT_LOCAL_DIFFUSERS_CANDIDATES:
        if (cand / "model_index.json").exists():
            return cand
    wan_dir = Path(r"D:\LLM AI Models\Wan-AI")
    if wan_dir.exists():
        for d in sorted(wan_dir.glob("*VACE*")):
            if d.is_dir() and (d / "model_index.json").exists():
                return d
    # Fall back to GGUF single-file weights
    for cand in DEFAULT_LOCAL_GGUF_CANDIDATES:
        if cand.exists():
            return cand
    # Scan D:\LLM AI Models\QuantStack for any *VACE*.gguf
    qs = Path(r"D:\LLM AI Models\QuantStack")
    if qs.exists():
        ggufs = sorted(qs.rglob("*VACE*.gguf"))
        if ggufs:
            return ggufs[0]
    return None


def _diffusion_wh(bw: int, bh: int, max_side: int = 0) -> Tuple[int, int]:
    """Cap internal Wan VACE diffusion canvas to `max_side` (multiples of 16, preserving aspect).
    Because the gateway already sends a tight crop around the target object, 512x288 keeps crisp
    object detail (upscaled on the gateway by Real-ESRGAN 2x) while running ~4-5x faster on 16 GB GPUs."""
    limit = max_side or int(os.environ.get("WAN_MAX_SIDE", "512"))
    if limit <= 0 or max(bw, bh) <= limit:
        return bw, bh
    scale = limit / float(max(bw, bh))
    dw = max(128, int(round(bw * scale / 16)) * 16)
    dh = max(128, int(round(bh * scale / 16)) * 16)
    return dw, dh


def mask_crop_box(
    masks: List[Image.Image], w: int, h: int, margin: float = 0.5, min_side: int = 256
) -> Tuple[int, int, int, int]:
    """Box around every masked pixel in the clip, grown by `margin` x its size on each side so Wan
    still sees the surrounding surface and light; sides are multiples of 16 (VAE x patch) and stay
    inside the frame. Attention cost grows with the square of the pixel count, so this is the big speed-up."""
    union = np.zeros((h, w), dtype=bool)
    for m in masks:
        union |= np.asarray(m.convert("L")) > 127
    ys, xs = np.nonzero(union)
    if xs.size == 0:
        return 0, 0, w, h

    def span(lo: int, hi: int, size: int) -> Tuple[int, int]:
        side = int(np.ceil((hi - lo) * (1 + 2 * margin) / 16)) * 16
        side = min(size // 16 * 16, max(min_side, side))
        start = max(0, min(size - side, int(round((lo + hi - side) / 2))))
        return start, start + side

    x0, x1 = span(int(xs.min()), int(xs.max()) + 1, w)
    y0, y1 = span(int(ys.min()), int(ys.max()) + 1, h)
    return x0, y0, x1, y1


class Wan21VACERunner:
    def __init__(
        self,
        driver: str = "auto",
        wan_model_path: str = "",
        companion_dir: str = "",
        comfyui_url: str = "http://127.0.0.1:8188",
    ):
        self.requested_driver = driver.lower()
        discovered = auto_discover_wan_weights(wan_model_path)
        self.wan_model_path = str(discovered) if discovered else wan_model_path
        self.companion_dir = Path(
            companion_dir or os.environ.get("WAN_VACE_COMPANION_DIR", str(DEFAULT_COMPANION_CACHE_DIR))
        )
        self.comfyui_url = comfyui_url.rstrip("/")
        self._diffusers_pipe: Any = None
        self._is_14b: bool = True

    def is_gguf_file(self) -> bool:
        return bool(self.wan_model_path) and Path(self.wan_model_path).is_file() and self.wan_model_path.lower().endswith(".gguf")

    def detect_hub_repo_id(self) -> str:
        """Match exact transformer architecture config (`14B` vs `1.3B`) to avoid tensor shape errors."""
        low = self.wan_model_path.lower()
        if "1.3b" in low or "1_3b" in low:
            self._is_14b = False
            return "Wan-AI/Wan2.1-VACE-1.3B-diffusers"
        if self.is_gguf_file():
            sz_gb = Path(self.wan_model_path).stat().st_size / (1024 ** 3)
            if sz_gb < 3.5:
                self._is_14b = False
                return "Wan-AI/Wan2.1-VACE-1.3B-diffusers"
        self._is_14b = True
        return "Wan-AI/Wan2.1-VACE-14B-diffusers"

    def has_pytorch_diffusers_runtime(self) -> bool:
        try:
            import diffusers  # type: ignore
            import torch  # type: ignore
            if self.is_gguf_file():
                import gguf  # type: ignore  # noqa: F401
            return hasattr(diffusers, "WanVACEPipeline") and torch.cuda.is_available()
        except Exception:
            return False

    def resolve_active_driver(self) -> str:
        if self.requested_driver in ("preview", "mock", "mock_preview"):
            return "preview"
        if self.requested_driver in ("diffusers", "gguf"):
            return "diffusers_gguf" if self.is_gguf_file() else "diffusers"
        if self.requested_driver == "comfyui":
            return "comfyui"

        # "auto": if local GGUF or diffusers directory exists AND PyTorch+Diffusers CUDA runtime is active
        if self.wan_model_path and Path(self.wan_model_path).exists() and self.has_pytorch_diffusers_runtime():
            return "diffusers_gguf" if self.is_gguf_file() else "diffusers"

        # Check if ComfyUI headless server (:8188) is online
        try:
            import urllib.request
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            if opener.open(f"{self.comfyui_url}/system_stats", timeout=1.0).status == 200:
                return "comfyui"
        except Exception:
            pass

        return "preview"

    def _encode_prompts_and_free_umt5(
        self, prompt: str, negative_prompt: str, hub_repo: str
    ) -> Tuple[Any, Any]:
        """
        Encode prompt & negative_prompt using quantized UMT5-XXL (~3.1 GB Q4_K_S)
        via official `WanVACEPipeline.encode_prompt`, then immediately free UMT5
        from RAM & VRAM before loading the 10.06 GB 14B VACE GGUF transformer!
        """
        import torch  # type: ignore
        from diffusers import WanVACEPipeline  # type: ignore
        from transformers import AutoTokenizer, UMT5EncoderModel  # type: ignore

        local_tok_dir = self.companion_dir / "tokenizer"
        local_umt5_gguf = self.companion_dir / "umt5-xxl-encoder-Q4_K_S.gguf"
        local_umt5_cfg = self.companion_dir / "text_encoder_config"

        if local_tok_dir.exists():
            tokenizer = AutoTokenizer.from_pretrained(str(local_tok_dir), local_files_only=True)
        else:
            tokenizer = AutoTokenizer.from_pretrained(hub_repo, subfolder="tokenizer")

        if local_umt5_gguf.exists():
            cfg_src = str(local_umt5_cfg) if local_umt5_cfg.exists() else "city96/umt5-xxl-encoder-gguf"
            text_encoder = UMT5EncoderModel.from_pretrained(
                str(local_umt5_gguf.parent),
                gguf_file=local_umt5_gguf.name,
                config=cfg_src,
                torch_dtype=torch.bfloat16,
            )
        else:
            text_encoder = UMT5EncoderModel.from_pretrained(
                "city96/umt5-xxl-encoder-gguf",
                gguf_file="umt5-xxl-encoder-Q4_K_S.gguf",
                torch_dtype=torch.bfloat16,
            )

        text_encoder.to("cuda")
        helper_pipe = WanVACEPipeline(
            tokenizer=tokenizer,
            text_encoder=text_encoder,
            transformer=None,
            vae=None,
            scheduler=None,
        )
        with torch.inference_mode():
            prompt_embeds, neg_prompt_embeds = helper_pipe.encode_prompt(
                prompt=prompt,
                negative_prompt=negative_prompt,
                do_classifier_free_guidance=True,
                num_videos_per_prompt=1,
                max_sequence_length=512,
                device=torch.device("cuda"),
                dtype=torch.bfloat16,
            )
            prompt_embeds = prompt_embeds.detach().cpu()
            neg_prompt_embeds = neg_prompt_embeds.detach().cpu()

        del helper_pipe, text_encoder, tokenizer
        gc.collect()
        torch.cuda.empty_cache()
        return prompt_embeds, neg_prompt_embeds

    def _load_vace_transformer_and_vae(self, hub_repo: str) -> Any:
        if self._diffusers_pipe is not None:
            return self._diffusers_pipe

        import torch  # type: ignore
        from diffusers import (  # type: ignore
            AutoencoderKLWan,
            GGUFQuantizationConfig,
            WanVACEPipeline,
            WanVACETransformer3DModel,
        )
        from diffusers.schedulers.scheduling_unipc_multistep import UniPCMultistepScheduler  # type: ignore

        local_vae_dir = self.companion_dir / "vae"
        local_trans_cfg = self.companion_dir / ("transformer_config_14b" if self._is_14b else "transformer_config_1_3b")
        local_sched_dir = self.companion_dir / "scheduler"

        if self.is_gguf_file():
            print(f"[Wan 2.1 VACE] Loading GGUF DiT backbone: {self.wan_model_path} ({'14B' if self._is_14b else '1.3B'})")
            cfg_kw: Dict[str, Any] = (
                {"config": str(local_trans_cfg)}
                if local_trans_cfg.exists()
                else {"config": hub_repo, "subfolder": "transformer"}
            )
            transformer = WanVACETransformer3DModel.from_single_file(
                self.wan_model_path,
                quantization_config=GGUFQuantizationConfig(compute_dtype=torch.bfloat16),
                torch_dtype=torch.bfloat16,
                **cfg_kw,
            )
            if local_vae_dir.exists():
                vae = AutoencoderKLWan.from_pretrained(str(local_vae_dir), torch_dtype=torch.float32, local_files_only=True)
            else:
                vae = AutoencoderKLWan.from_pretrained(hub_repo, subfolder="vae", torch_dtype=torch.float32)

            if local_sched_dir.exists():
                scheduler = UniPCMultistepScheduler.from_pretrained(str(local_sched_dir), flow_shift=3.0, local_files_only=True)
            else:
                scheduler = UniPCMultistepScheduler.from_pretrained(hub_repo, subfolder="scheduler", flow_shift=3.0)

            pipe = WanVACEPipeline(
                tokenizer=None,
                text_encoder=None,
                transformer=transformer,
                vae=vae,
                scheduler=scheduler,
            )
        else:
            print(f"[Wan 2.1 VACE] Loading diffusers directory: {self.wan_model_path}")
            # Wan's VAE is meant to run in fp32 (diffusers' Wan examples); the rest in bf16.
            vae = AutoencoderKLWan.from_pretrained(self.wan_model_path, subfolder="vae", torch_dtype=torch.float32)
            pipe = WanVACEPipeline.from_pretrained(self.wan_model_path, vae=vae, torch_dtype=torch.bfloat16)
            pipe.scheduler = UniPCMultistepScheduler.from_config(pipe.scheduler.config, flow_shift=3.0)

        pipe.vae.enable_tiling()
        if hasattr(pipe.vae, "enable_slicing"):
            pipe.vae.enable_slicing()
        pipe.enable_model_cpu_offload()
        self._diffusers_pipe = pipe
        return pipe

    def inpaint_chunk_480p(
        self,
        control_video_path: Path,
        mask_video_or_png_path: Path,
        brand_ref_png_path: Optional[Path],
        bbox_norm: List[float],
        vace_prompt: str,
        negative_prompt: str,
        out_video_path: Path,
        prev_chunk_last_frame_path: Optional[Path] = None,
        target_w: int = 832,
        target_h: int = 480,
        fps: int = 16,
        num_inference_steps: int = 14,
    ) -> Tuple[Path, str]:
        active_driver = self.resolve_active_driver()
        out_video_path.parent.mkdir(parents=True, exist_ok=True)
        steps = int(os.environ.get("WAN_STEPS", str(num_inference_steps)))

        frames = self._read_video_frames_rgb(control_video_path, target_w, target_h, fps)
        masks = self._read_mask_frames_l(mask_video_or_png_path, len(frames), target_w, target_h)

        if active_driver in ("diffusers_gguf", "diffusers"):
            box = mask_crop_box(masks, target_w, target_h)
            bw, bh = box[2] - box[0], box[3] - box[1]
            dw, dh = _diffusion_wh(bw, bh)
            print(
                f"  [Wan 2.1 VACE] Crop {box} ({bw}x{bh} of {target_w}x{target_h}) -> "
                f"diffusion {dw}x{dh} @ {steps} steps ({len(frames)} frames)"
            )
            anchor = prev_chunk_last_frame_path
            if anchor and anchor.exists():
                anchor = out_video_path.parent / "prev_anchor_crop.png"
                anc_im = Image.open(prev_chunk_last_frame_path).convert("RGB").resize((target_w, target_h)).crop(box)
                if (dw, dh) != (bw, bh):
                    anc_im = anc_im.resize((dw, dh), Image.Resampling.LANCZOS)
                anc_im.save(anchor)
            # VACE adds new content only where the mask is hard 1 and the pixels are neutral gray;
            # given the original desk pixels it just re-tints them (seen in the first 1.3B test).
            hard_box = [m.crop(box).point(lambda v: 255 if v > 127 else 0) for m in masks]
            gray_box = Image.new("RGB", (bw, bh), (128, 128, 128))
            ctrl_inputs = [Image.composite(gray_box, f.crop(box), hm) for f, hm in zip(frames, hard_box)]
            if (dw, dh) != (bw, bh):
                ctrl_inputs = [im.resize((dw, dh), Image.Resampling.LANCZOS) for im in ctrl_inputs]
                hard_inputs = [
                    hm.resize((dw, dh), Image.Resampling.NEAREST).point(lambda v: 255 if v > 127 else 0)
                    for hm in hard_box
                ]
            else:
                hard_inputs = hard_box
            generated = self._run_diffusers_chained(
                frames=ctrl_inputs,
                masks=hard_inputs,
                brand_ref_png_path=brand_ref_png_path,
                vace_prompt=vace_prompt,
                negative_prompt=negative_prompt,
                prev_anchor_path=anchor,
                target_w=dw,
                target_h=dh,
                steps=steps,
            )
            # Paste through the mask: outside it the frame stays the original pixels, not a VAE round-trip.
            edited_frames = []
            for frame, gen, mask in zip(frames, generated, masks):
                if gen.size != (bw, bh):
                    gen = gen.resize((bw, bh), Image.Resampling.LANCZOS)
                frame = frame.copy()
                frame.paste(gen, box[:2], mask.crop(box))
                edited_frames.append(frame)
        else:
            edited_frames = self._run_realistic_preview_compositor(
                frames=frames,
                masks=masks,
                brand_ref_png_path=brand_ref_png_path,
                bbox_norm=bbox_norm,
            )
            if self.wan_model_path and Path(self.wan_model_path).exists():
                active_driver = "preview_compositor (no Wan: run prefetch_offline_weights.py, then --vace-driver diffusers)"
            else:
                active_driver = "preview_compositor"

        self._write_video_frames_rgb(edited_frames, out_video_path, target_w, target_h, fps)
        return out_video_path, active_driver

    def _run_diffusers_chained(
        self,
        frames: List[Image.Image],
        masks: List[Image.Image],
        brand_ref_png_path: Optional[Path],
        vace_prompt: str,
        negative_prompt: str,
        prev_anchor_path: Optional[Path],
        target_w: int,
        target_h: int,
        steps: int,
    ) -> List[Image.Image]:
        import torch  # type: ignore

        # Free LM Studio VRAM before loading Wan VACE!
        hub_repo = self.detect_hub_repo_id()
        ensure_vram_for_wan21(required_free_mb=12500 if self._is_14b else 11500)

        torch.cuda.empty_cache()
        if self.is_gguf_file():
            # GGUF has no text encoder: encode once with a separate UMT5, then free it before the DiT loads.
            prompt_embeds_cpu, neg_embeds_cpu = self._encode_prompts_and_free_umt5(
                prompt=vace_prompt,
                negative_prompt=negative_prompt,
                hub_repo=hub_repo,
            )
            pipe = self._load_vace_transformer_and_vae(hub_repo)
            text_kw: Dict[str, Any] = {
                "prompt_embeds": prompt_embeds_cpu.to("cuda", dtype=torch.bfloat16),
                "negative_prompt_embeds": neg_embeds_cpu.to("cuda", dtype=torch.bfloat16),
            }
        else:
            # Diffusers folder ships its own UMT5; the pipeline encodes and CPU-offloads it per call.
            pipe = self._load_vace_transformer_and_vae(hub_repo)
            text_kw = {"prompt": vace_prompt, "negative_prompt": negative_prompt}
        ref_imgs: List[Image.Image] = []
        if brand_ref_png_path and brand_ref_png_path.exists():
            ref = Image.open(brand_ref_png_path).convert("RGBA")
            # On white, like diffusers' reference canvas: convert("RGB") turned transparent pixels black.
            ref_imgs.append(Image.alpha_composite(Image.new("RGBA", ref.size, "white"), ref).convert("RGB"))

        # 49 frames (~3.06s @ 16fps) keeps 14B Q4_K_S safely under 14 GB VRAM on RTX 3080 16GB;
        # 81 frames (~5.06s @ 16fps) is used for 1.3B models.
        win_len = 49 if self._is_14b else 81
        overlap = 4
        total_f = len(frames)
        # Full-length windows spread evenly (overlap >= 4): every 17-57-frame window we tried drifted in colour
        # within a few seconds, every 81-frame one stayed stable.
        n_win = max(1, -(-(total_f - overlap) // (win_len - overlap)))
        starts = [round(i * (total_f - win_len) / (n_win - 1)) for i in range(n_win)] if n_win > 1 else [0]

        out_frames: List[Image.Image] = list(frames)
        prev_end = 0

        for win_idx, cursor in enumerate(starts):
            ctx = prev_end - cursor  # already-generated frames at the window start, kept as context
            end = min(total_f, cursor + win_len)
            sub_f = [im.copy() for im in out_frames[cursor:end]]
            sub_m = [mk.copy() for mk in masks[cursor:end]]

            orig_len = len(sub_f)
            valid_len = max(17, (orig_len + 2) // 4 * 4 + 1)  # Wan needs 4k+1 frames: pad up, never cut
            while len(sub_f) < valid_len:
                sub_f.append(sub_f[-1].copy())
                sub_m.append(sub_m[-1].copy())

            if win_idx > 0:
                for k in range(min(ctx, len(sub_m))):
                    sub_m[k] = Image.new("L", (target_w, target_h), 0)
            elif prev_anchor_path and prev_anchor_path.exists():
                sub_f[0] = Image.open(prev_anchor_path).convert("RGB").resize((target_w, target_h))
                sub_m[0] = Image.new("L", (target_w, target_h), 0)

            print(
                f"  [Wan 2.1 VACE {'14B-GGUF' if self._is_14b else '1.3B'}] "
                f"Window {win_idx + 1}: frames {cursor}..{end} ({len(sub_f)}f @ {target_w}x{target_h})"
            )
            with torch.inference_mode():
                result = pipe(
                    video=sub_f,
                    mask=sub_m,
                    reference_images=ref_imgs if ref_imgs else None,
                    **text_kw,
                    height=target_h,
                    width=target_w,
                    num_frames=len(sub_f),
                    num_inference_steps=steps,
                    guidance_scale=5.0,
                    generator=torch.Generator().manual_seed(0),  # same noise every window keeps the object's look
                ).frames[0]

            gen_pil = [
                Image.fromarray((np.clip(f, 0, 1) * 255).astype(np.uint8)) if isinstance(f, np.ndarray) else f.convert("RGB")
                for f in result[:orig_len]
            ]

            for local_i, pil_im in enumerate(gen_pil):
                g_idx = cursor + local_i
                if local_i < ctx:
                    alpha = (local_i + 1) / float(ctx + 1)
                    out_frames[g_idx] = Image.blend(out_frames[g_idx], pil_im, alpha)
                else:
                    out_frames[g_idx] = pil_im

            torch.cuda.empty_cache()
            prev_end = end

        del text_kw
        torch.cuda.empty_cache()
        return out_frames

    def _run_realistic_preview_compositor(
        self,
        frames: List[Image.Image],
        masks: List[Image.Image],
        brand_ref_png_path: Optional[Path],
        bbox_norm: List[float],
    ) -> List[Image.Image]:
        if not frames:
            return []
        w, h = frames[0].size
        x1 = int(round(bbox_norm[0] * w))
        y1 = int(round(bbox_norm[1] * h))
        x2 = int(round(bbox_norm[2] * w))
        y2 = int(round(bbox_norm[3] * h))
        bw, bh = max(24, x2 - x1), max(24, y2 - y1)

        if brand_ref_png_path and brand_ref_png_path.exists():
            asset = Image.open(brand_ref_png_path).convert("RGBA")
        else:
            asset = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
            d = ImageDraw.Draw(asset)
            d.rounded_rectangle([20, 20, 180, 180], radius=24, fill=(235, 45, 65, 245), outline=(255, 215, 80, 255), width=5)

        aw, ah = asset.size
        scale = min(bw / max(1.0, float(aw)), bh / max(1.0, float(ah))) * 0.86
        nw, nh = max(16, int(round(aw * scale))), max(16, int(round(ah * scale)))
        asset_resized = asset.resize((nw, nh), Image.Resampling.LANCZOS)

        px = x1 + (bw - nw) // 2
        py = y1 + (bh - nh) // 2

        shadow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        sd = ImageDraw.Draw(shadow_layer)
        sd.ellipse([px + 4, py + nh - 10, px + nw + 8, py + nh + 10], fill=(10, 8, 12, 125))
        shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=5))

        out: List[Image.Image] = []
        for frame in frames:
            crop_arr = np.asarray(frame.crop((x1, y1, x2, y2)), dtype=np.float32)
            scene_luma = float(np.mean(crop_arr)) / 255.0 if crop_arr.size else 0.5
            light_factor = float(np.clip(0.68 + 0.55 * scene_luma, 0.55, 1.18))

            rgb_part, alpha_part = asset_resized.convert("RGB"), asset_resized.split()[3]
            lit_rgb = ImageEnhance.Brightness(rgb_part).enhance(light_factor)
            lit_asset = Image.merge("RGBA", (*lit_rgb.split(), alpha_part))

            canvas = frame.convert("RGBA")
            canvas = Image.alpha_composite(canvas, shadow_layer)
            layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            layer.paste(lit_asset, (px, py), lit_asset)
            out.append(Image.alpha_composite(canvas, layer).convert("RGB"))
        return out

    @staticmethod
    def _read_video_frames_rgb(video_path: Path, w: int, h: int, fps: int) -> List[Image.Image]:
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        vf = (
            f"fps={fps},scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"
        )
        cmd = [
            ffmpeg, "-hide_banner", "-v", "error",
            "-i", str(video_path),
            "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ]
        raw = subprocess.run(cmd, capture_output=True, check=True).stdout
        f_size = w * h * 3
        n = len(raw) // f_size
        return [
            Image.fromarray(
                np.frombuffer(raw[i * f_size : (i + 1) * f_size], dtype=np.uint8).reshape((h, w, 3)),
                mode="RGB",
            )
            for i in range(n)
        ]

    @staticmethod
    def _read_mask_frames_l(mask_path: Path, target_count: int, w: int, h: int) -> List[Image.Image]:
        if mask_path.suffix.lower() in (".png", ".jpg", ".jpeg"):
            m = Image.open(mask_path).convert("L").resize((w, h), Image.Resampling.BILINEAR)
            return [m.copy() for _ in range(max(1, target_count))]

        rgb_masks = Wan21VACERunner._read_video_frames_rgb(mask_path, w, h, fps=16)
        l_masks = [im.convert("L") for im in rgb_masks]
        if not l_masks:
            return [Image.new("L", (w, h), 255) for _ in range(max(1, target_count))]
        while len(l_masks) < target_count:
            l_masks.append(l_masks[-1].copy())
        return l_masks[:target_count]

    @staticmethod
    def _write_video_frames_rgb(frames: List[Image.Image], out_path: Path, w: int, h: int, fps: int) -> None:
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        cmd = [
            ffmpeg, "-y", "-hide_banner", "-v", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps),
            "-i", "-",
            "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
            str(out_path),
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        assert proc.stdin is not None
        for im in frames:
            if im.size != (w, h):
                im = im.resize((w, h), Image.Resampling.BILINEAR)
            proc.stdin.write(im.convert("RGB").tobytes())
        proc.stdin.close()
        proc.wait()
