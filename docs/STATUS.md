# Status (2026-12-12)

## Verified end to end (preview mode)

Gateway (:8000) → heavy node (:8001) → LM Studio, on one laptop over localhost, with the 110 s demo creator video:

- Explicit sponsor (`citrus_spark_soda`) and audience-matched sponsor (78 % female festival stage →
  Victoria's Secret pop-up) both complete in ~76–90 s.
- 75 s scene → 5 × 15 s chunks → 110 s output video with the original audio track.
- SSE stream closes when the job ends.
- Planner: `qwen/qwen3-vl-8b`, ~8 s per plan once loaded; real compliance score from the model.

"Preview mode" means **no Wan generation**: the sponsor image is composited in 2D. Every job's
`engines_used.generation` says which driver ran.

## Fixed in this pass

| Problem | Fix |
|---|---|
| QA returned "passed, 91–92" whenever it failed or the model was text-only; scores clamped to ≥ 70 | Real verdict or `qa_passed: false` / `manual_review`; QA uses the vision model |
| Planner fallback said "Clean pre-filmed scene verified", safety 95 | Says "NOT checked", safety 0 |
| Planner was text-only Gemma: mask boxes guessed blind (store pasted over the presenter's face) | Planner uses Qwen3-VL-8B and gets one full-size key frame for coordinates |
| LM Studio JIT-loaded Qwen-VL with a 131k context on the CPU → 240 s timeouts | Director loads the model with `--gpu max -c 16384` |
| Qwen-VL looped in free-text fields until JSON was cut off | `maxLength` caps in the JSON schemas |
| SSE never closed (client hung) | Close the connection after the final event |
| 600 s timeout on Wan calls | Connect timeout only |
| Chunk size 30 s | Default 15 s (`chunk_size_sec`) |

## Known limits

- **Background placements can still cover the presenter in preview mode.** Qwen3-VL-8B names the right
  target ("wall behind the presenter, excluding the presenter") but draws the box too wide. With
  Grounded-SAM2 installed on the gateway, the mask comes from that text and excludes the person; the
  preview compositor just fills the box.
- **QA fails preview renders** — correctly: it compares a flat 2D paste against a photorealistic Wan prompt.
- **Wan 2.1 VACE 1.3B (2026-12-12):** project venv `.venv` (torch 2.11 cu128, diffusers 0.43) is set up and
  `vace_runner` can load a diffusers folder (`--vace-driver diffusers --wan-model-path "D:\LLM AI Models\Wan-AI\Wan2.1-VACE-1.3B-diffusers"`),
  using the folder's own text encoder. The 19 GB download (11.4 GB text encoder, 7.2 GB fp32 transformer, 0.5 GB VAE)
  was paused at ~150 MB: the laptop was on a phone hotspot at 0.02–0.46 MB/s. Resume on a fast connection with
  `snapshot_download('Wan-AI/Wan2.1-VACE-1.3B-diffusers', local_dir=..., ignore_patterns=['assets/*'])`; it picks up where it stopped.
- **Real Wan 2.1 VACE has not run yet.** Only the 10 GB transformer GGUF is on disk
  (`D:\LLM AI Models\QuantStack\Wan2.1_14B_VACE-GGUF\`). Missing: `diffusers`, and the VAE + text
  encoder (`prefetch_offline_weights.py`, ~3.6 GB). Loading the UMT5 text encoder from city96's GGUF via
  `transformers` is untested.
- **14B speed (estimate, not measured):** a 14B model at 832×480 on a laptop RTX 3080 is likely tens of
  minutes per 3 s window, i.e. hours per 15 s chunk. `Wan2.1-VACE-1.3B` is ~10× less compute.
- Gateway accepts any local `video_path` from the UI and serves it back. Fine on a private LAN, not on the internet.

## Ideas discussed

- Frame interpolation (RIFE, e.g. `rife-ncnn-vulkan`): generate Wan at 8 fps, interpolate to the source
  fps. Halves Wan compute and removes the 16 fps → 24/30 fps judder. Game-only FSR 3 / DLSS frame
  generation cannot be used on video files (they need engine motion vectors and depth).
- Upscaling on the gateway: `realesrgan-ncnn-vulkan` (NVIDIA and AMD, single exe) is already detected by
  `upscale_compositor.py`.
