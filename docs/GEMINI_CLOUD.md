# Placement on the Gemini API (Nano Banana 3 + Omni)

Since 2026-12-13 the gateway (`gateway/gateway_server.py`, port 8000) can run the generative step on the
Gemini API instead of the 16 GB heavy node. Everything around it still runs on our own machine.

| Step | Where it runs | Code |
|---|---|---|
| Upload, scene/shot analysis, speech & silence map, chunking | **local** (ffmpeg, numpy) | `gateway_server.py` |
| Sponsor ↔ audience match, catalog | **local** | `shared/`, `gateway_storage/sponsor_assets` |
| Brief → one English editor instruction (Romanian in, English out; keeps the original text if the model is off) | **local**, Qwen3 4B in LM Studio | `shared/local_llm.english_placement_prompt` |
| Brand safety + edit plan (where the product goes, named by the physical object, never by frame position) | Gemini API, `gemini-4-neon` | `gemini_cloud.plan_and_comply` |
| Keyframe edits: first keyframe from the sponsor photo, each later keyframe from the previous *edited* one, so the product stays on the same object | Gemini API, `gemini-nano-banana-3` (falls back to `gemini-3.1-flash-image`) | `engine/omni_video.py`, `dispatcher.image_edit` |
| Motion between keyframes (≤ 10 s windows, 720p) | Gemini API, `gemini-omni-1.2-flash` | `omni_video.render_omni_clip_edit` |
| Conform Omni output to the exact frame count, fps and colour of the source; splice; **original audio 100 % kept** | **local** (ffmpeg) | `omni_video.py`, `upscale_compositor.splice_chunks_with_original_audio` |
| Final QA on a mid-chunk frame | Gemini API, `gemini-4-neon` | `gemini_cloud.final_qa` (says "QA not run" if the call fails, never a fake pass) |

## Turning it on

`.env` in the repo root (git-ignored, never commit it):

```
GEMINI_API_KEY=...
GEMINI_MAX_EDIT_SEC=30   # cap on the edited span per job
```

`USE_GEMINI_CLOUD=0` forces the old heavy-node path. `/api/health` shows `engines.backend == "gemini_api"` when the
cloud path is active.

```
.venv/Scripts/python.exe gateway/gateway_server.py --host 127.0.0.1 --port 8000
```

**Always bind it to 127.0.0.1.** The gateway accepts any local file path (`video_path`, `brand_image_path`) and
every job spends API credit. The web app reaches it through Vite's `/gateway` proxy (`web/vite.config.ts`), and the
chat reaches it from the platform API (`SEAMLY_GATEWAY_URL`, default `http://127.0.0.1:8000`).

## Cost and speed (measured 2026-12-13, 6 s 720×1280 clip)

About $0.07 per output second at 720p; a 6 s clip ≈ $0.45. 2–3 minutes per job (Nano Banana ≈ 20 s per keyframe,
Omni ≈ 30 s per window). Output keeps the source size, fps and audio.

## What we did not take from Raul's zip

`segment_sam2` flags that `workers/run_sam2.py` does not accept (would break `tier2_composite.py`), the
blender/scene-geometry helpers (their workers are missing), `HF_HUB_DISABLE_XET` and the occlusion load tweak.

## Known limits

- **Omni regenerates the shot between keyframes.** It only gets the first and last edited keyframe plus a motion
  prompt, never the source video, so the person's motion, the camera path and even the face drift from the
  original after frame 0; with the original audio laid on top, lip sync is lost. Measured 2026-12-13 on a 6 s
  clip. True video-to-video editing (source clip as input) exists in the API but returns
  `content_blocked: Using uploaded video or audio for video generation isn't available in your region` here.
  Until that changes, the faithful option is to make only the product's look with Nano Banana and carry it across
  the *original* frames with the local tracker (`engine/tier3_object.py`, `tools/place_round_product.py`).

- QA is one frame. It is honest but narrow: a product that is only visible for part of the chunk can be judged on
  a frame where it is out of view (mitigated by taking the mid-chunk frame).
- Generated label text can come out garbled; the QA usually flags it.
- Jobs live in the gateway's memory: a gateway restart forgets running jobs (the chat marks them failed).
