# Architecture

Seamly puts a sponsor's product into an already-filmed video (a soda can on a desk, a logo on a shirt,
a pop-up store behind a festival stage) and matches the sponsor to the audience.

## Two laptops, one UI

```
React UI ──HTTP/SSE──▶ Gateway (Raul, 8 GB GPU, :8000) ──JSON over LAN──▶ Heavy node (16 GB GPU, :8001)
                        raul_gateway_8gb/gateway_server.py               radu_heavy_node_16gb_vram/server.py
```

The UI only talks to the gateway. Full-resolution video stays on the gateway laptop; only a storyboard
JPEG and 480p chunks cross the network.

| Step | Where | Code |
|---|---|---|
| Sponsor ↔ audience matching (female/male ratio, venue, interests) | gateway | `shared/sponsor_catalog.py` |
| Scene cuts, speech pauses, storyboard | gateway | `adspot_finder.py` (FFmpeg + NumPy) |
| Brand-safety check + edit plan (span, mask box, Wan prompt) | heavy node, LM Studio VLM | `radu_heavy_node_16gb_vram/vlm_director.py` |
| Video mask for the placement region | gateway | `raul_gateway_8gb/masking_sam2.py` |
| Flat logo tracking (no generation) | gateway | `raul_gateway_8gb/tracking_cotracker.py` |
| Wan 2.1 VACE inpainting, chained windows | heavy node | `radu_heavy_node_16gb_vram/vace_runner.py` |
| Tracked product composite (exact logo; real brands on real footage) — not routed yet | gateway | `raul_gateway_8gb/object_compositor.py` |
| Occlusion for the composite: person matting (Robust Video Matting) + Depth Anything V2 Small for any closer object; shot/jump-cut detection | gateway | `raul_gateway_8gb/person_mask.py` |
| Website (landing, Studio → gateway API, Agent AI brief chat, discover, profile, login via the platform API on :8002, end-to-end encrypted sponsor↔creator chat with a Studio brief, see `docs/CHAT.md`); see `web/README.md` | browser | `web/` |
| Presentation video (Remotion, built from site screenshots + the demo clip); see `presentation/README.md` | render on any PC | `presentation/` |
| Creator & company import (YouTube crawl → unclaimed partner / brand profiles); see `docs/CREATOR_IMPORT.md` | any PC | `app/creator_import.py` |
| One-command round-product placement (lathe 3D + anchor tracking + occlusion + motion blur + tone match) | CLI | `tools/place_round_product.py` |
| Upscale only the masked region back onto native frames, splice original audio | gateway | `raul_gateway_8gb/upscale_compositor.py` |
| Final QA on a rendered frame | heavy node, LM Studio VLM | `radu_heavy_node_16gb_vram/vlm_director.py` |

Long ad-spots are cut into 15 s chunks (`chunk_size_sec`, was 30 s); each chunk is generated in short overlapping Wan windows
(49 frames for 14B, 81 for 1.3B, 4-frame cross-fade).

## Models (heavy node)

- Planning and QA use **`qwen/qwen3-vl-8b`** in LM Studio, because both need to *see* frames. The director
  loads it fully on the GPU with a 16k context (`vram_guard.load_lm_studio_model_on_gpu`); LM Studio's
  default JIT load used a 131k context, spilled to the CPU and took over 4 minutes per call.
- Before Wan runs, all LM Studio models are unloaded (`vram_guard.ensure_vram_for_wan21`).
- Wan generates only a crop around the mask (`vace_runner.mask_crop_box`: mask bounds + 50 % margin, ≥ 256 px,
  multiples of 16) and the result is pasted back through the mask, so pixels outside it are the original ones.
  Masked pixels go in as neutral gray with a hard mask — that is how VACE knows to add new content there.
- Wan driver is chosen by `--vace-driver`: `preview` (2D composite, no AI generation — for UI work and
  demos), `diffusers` (real Wan 2.1 VACE), `comfyui`, or `auto`.

## Honesty rules in the code

- If the LLM planner fails, a heuristic plan is used and compliance says **"NOT checked"** with
  `brand_safety_score: 0`.
- If QA cannot run, it reports `qa_passed: false`, scores 0, `recommended_action: "manual_review"`.
  Scores are never clamped upward.
- `engines_used.generation` in every job says which driver really ran (`preview_compositor` = no Wan).

## Frontend contract

`frontend_contract/` — TypeScript types, a client with SSE progress, and `UI_INTEGRATION_GUIDE.md`.
