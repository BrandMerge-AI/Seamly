# Placement on the Gemini Interactions API (Full Nano Banana 3 + Omni 1.2 Flash)

Since 2026-12-13 the gateway (`gateway/gateway_server.py`, port 8000) can run the generative step on the
Gemini **Interactions API** (`POST /v1beta/interactions`) instead of the 16 GB heavy node. Everything around it
still runs on our own machine.

| Step | Where it runs | Code |
|---|---|---|
| Upload, scene/shot analysis, speech & silence map, chunking | **local** (ffmpeg, numpy) | `gateway/gateway_server.py` |
| Sponsor ↔ audience match, catalog | **local** | `shared/`, `gateway_storage/sponsor_assets` |
| Brief → one English editor instruction (Romanian in, English out; keeps the original text if the model is off) | **local**, Qwen3 4B in LM Studio | `shared/local_llm.english_placement_prompt` |
| Brand safety + edit plan (where the product goes, named by the physical object, never by frame position) | Gemini Interactions API, `gemini-4-neon` (thinking: medium, JSON `response_format`) | `gateway/gemini_cloud.plan_and_comply`, `engine/omni_video.ask_neon` |
| High-res visual anchor per ≤ 15 s window (matched `aspect_ratio`, `2K` output, `thinking_level=high`, multi-turn `previous_interaction_id` chaining) | Gemini Interactions API, `gemini-nano-banana-3` (ladder: `2.1` → `gemini-3-pro-image` → `gemini-3.1-flash-image`) | `engine/dispatcher.gemini_image_edit`, `engine/omni_video.render_omni_video_edit` |
| Direct uploaded-video editing (source video uploaded via Gemini Files API, edited with Nano Banana 3 anchor + sponsor photo as reference images; temp file deleted in `finally`) | Gemini Files + Interactions API, `gemini-omni-1.2-flash` (720p/1080p/4K, URI delivery) | `engine/omni_video.upload_video_file`, `render_omni_video_edit`, `omni_create_interaction` |
| Conform edited output to the exact frame count, fps and colour of the source; splice; **original audio 100 % kept** | **local** (ffmpeg) | `engine/omni_video.conform_video_to_slice`, `upscale_compositor.splice_chunks_with_original_audio` |
| Final QA on a mid-chunk frame | Gemini Interactions API, `gemini-4-neon` | `gateway/gemini_cloud.final_qa` (says "QA not run" if the call fails, never a fake pass) |

## Turning it on

`.env` in the repo root (git-ignored, never commit it):

```env
GEMINI_API_KEY=...
GEMINI_API_KEY_FALLBACK=...         # second key, used when the first expires or runs out of credit
GEMINI_MAX_EDIT_SEC=30              # cap on the edited span per job
GEMINI_VIDEO_ROUTE=video_edit       # default: direct Files API + Omni 1.2 Flash video editing
                                    # set keyframe_bridge for image-only dual-keyframe Omni interpolation
GEMINI_IMAGE_MODEL=gemini-nano-banana-3
GEMINI_IMAGE_SIZE=2K                # 1K, 2K, 4K, or AUTO
GEMINI_IMAGE_THINKING=high          # minimal, medium, high
GEMINI_VIDEO_MODEL=gemini-omni-1.2-flash
GEMINI_DIRECTOR_MODEL=gemini-4-neon
OMNI_RESOLUTION=720p                # 360p, 720p, 1080p, 4k
```

`USE_GEMINI_CLOUD=0` forces the old heavy-node path. `/api/health` shows `engines.backend == "gemini_api"`,
`engines.api == "interactions"`, and the active `video_route`, `image_model`, `image_size`, and `video_model`.

```powershell
.venv\Scripts\python.exe gateway\gateway_server.py --host 127.0.0.1 --port 8000
```

**Always bind it to 127.0.0.1.** The gateway accepts any local file path (`video_path`, `brand_image_path`) and
every job spends API credit. The web app reaches it through Vite's `/gateway` proxy (`web/vite.config.ts`), and the
chat reaches it from the platform API (`SEAMLY_GATEWAY_URL`, default `http://127.0.0.1:8000`).

## Routes

- **`video_edit` (default):** splits each chunk along scene cuts into ≤ 15 s windows, renders a `2K` Nano Banana 3
  visual anchor per window (chained with `previous_interaction_id` so the product stays identical across windows),
  uploads each audio-free source window to the Gemini Files API, and edits the real uploaded video directly with
  `gemini-omni-1.2-flash` using the Nano Banana 3 anchor and sponsor photo as reference images. Preserves the
  creator's real faces, lip sync, hand gestures, and camera path; original audio is spliced back 100 % locally.
- **`keyframe_bridge` (optional, alias `omni`):** image-only route — Nano Banana 3 edits the first and last
  boundary keyframes of each ≤ 10 s window (multi-turn chained at `2K`), and Omni 1.2 Flash interpolates between
  them. Useful only when uploaded-video editing is unavailable; see Known limits below.

**Key fallback.** If a planning, edit or QA step fails because the key is expired, invalid or out of quota
(`API_KEY_INVALID`, `RESOURCE_EXHAUSTED`, billing, HTTP 401), the gateway retires that key and reruns the step once on
`GEMINI_API_KEY_FALLBACK` (`dispatcher.rotate_gemini_key`, `gemini_cloud._key_fallback`). Other failures, such as the
region block, never touch the second key. A per-minute rate limit that outlasts the built-in retry also counts as
quota and switches. The switch lasts until the gateway restarts, which tries the first key again.

## Cost and speed

- **Nano Banana 3 / 2.1:** ~$0.03–$0.05 per `1K`/`2K` anchor frame.
- **Omni 1.2 Flash:** ~$0.07 per output second at 720p (~$0.023/s at 360p, ~$0.104/s at 1080p). A 10 s clip at
  720p is ~$0.75 total. `GEMINI_MAX_EDIT_SEC` caps the edited span.

## Known limits

- **Uploaded-video editing region availability:** Gemini Omni 1.2 Flash's direct video editing (`video_edit`) is not
  available in the EEA, Switzerland, and the UK; calling it from those regions returns `content_blocked` from the
  API. The pipeline surfaces that API error directly rather than silently degrading into a low-quality workaround.
  Only set `GEMINI_VIDEO_ROUTE=keyframe_bridge` if you intentionally want image-only dual-keyframe interpolation
  (which regenerates motion between boundary keyframes and does not preserve lip sync).
- **Audio input:** source windows uploaded to the Files API are stripped of audio (`-an`), since Omni does not accept
  audio inputs; 100 % of the original audio is spliced back locally by FFmpeg.
- **QA is one frame.** It is honest but narrow: a product visible for only part of the chunk is checked on a
  mid-chunk frame.
- **Jobs live in the gateway's memory:** a gateway restart forgets running jobs (the chat marks them failed).
