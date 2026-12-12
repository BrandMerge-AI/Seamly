# Seamly — Backend & 4K Video Engine

Brand × content-partner collaboration backend and 4K-preserving AI video editing pipeline (`<= 40s`, up to `3840x2160`).

## Repo Layout

- `app/` — FastAPI backend (`:8000`), SQLite DB (`seamly.db`), background render queue, `/storage` HTTP `206` Range static video server, OpenAPI docs at `/docs`.
- `video-engine/` — Frame-exact FFmpeg/NVENC slicer & splicer, 720p proxy builder, Tier 1 planar tracker/warper, Tier 2 localized `832x480` VACE crop-and-composite pipeline, and isolated 8 GB VRAM GPU worker dispatcher (`workers/`).
- `shared/schemas.py` — Shared Pydantic contract between `app/`, `video-engine/`, and the remote 16 GB `/ai-worker`.
- `mock_ai_server/` — Local FastAPI stand-in (`:8001`) implementing `/health`, `/analyze`, and `/inpaint`.

## Quick Start

Requirements: **Python 3.12** and **FFmpeg / ffprobe** (`winget install Gyan.FFmpeg`).

```powershell
# 1. Install backend dependencies into .venv
uv pip install -r requirements.txt

# 2. (Optional) Install isolated GPU vision workers (Grounded-SAM 2, CoTracker3, Real-ESRGAN, RIFE)
powershell -ExecutionPolicy Bypass -File .\setup_models.ps1

# 3. Configure environment (.env)
Copy-Item .env.example .env
# Set USE_REAL_WORKERS=true in .env to enable GPU vision workers, or false for fast OpenCV/FFmpeg fallbacks.
```

Run locally (two terminals from repo root):

```powershell
# Terminal 1: Mock AI Worker (omit when pointing AI_SERVER_URL to colleague's 16GB server)
.\.venv\Scripts\uvicorn.exe mock_ai_server.main:app --host 127.0.0.1 --port 8001

# Terminal 2: Seamly Backend API (Swagger UI at http://127.0.0.1:8000/docs)
.\.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000
```

## Frontend Integration Notes (`/docs`)

- **CORS & Streaming:** `CORSMiddleware` allows all origins (`*`). Every `VideoVersion` returns `file_url` (native 4K) and `proxy_url` (`<=720p`) served from `/storage/...` with HTTP `206` Range scrubbing.
- **Polling:** `POST /projects/{id}/upload` and `POST /projects/{id}/edits` return an `EditJob` (`202 Accepted`). Poll `GET /jobs/{job_id}` until `status` is `"ready"` or `"failed"`.
- **Bounding Boxes (`POST /projects/{id}/edits`):**
  - `bbox_x`, `bbox_y`, `bbox_w`, `bbox_h` are **pixel coordinates on the `proxy_url` video** (see `analysis.proxy_width` × `analysis.proxy_height`, typically `1280x720`), **not** normalized `0..1` floats. Minimum size is `4x4` px.
  - Leave all four `bbox_*` fields **empty/omitted** to automatically use the overlapping `/analyze` segment (or GroundingDINO text detection in `tier2_inpaint` when `USE_REAL_WORKERS=true`).
- **`mask_mode` (optional on `POST /projects/{id}/edits`, default `"auto"`):**
  - `"auto"`: SAM 2 object tracking with automatic static-box fallback when placing products onto empty surfaces.
  - `"dino"`: Locate `prompt` with GroundingDINO on frame 0, then track with SAM 2.
  - `"box"`: Clean 12px-feathered rectangular mask (recommended when inserting a product onto an empty table/wall/sky).
  - `"sam2"`: Force SAM 2 segmentation inside `bbox`.

## Colleague 16 GB `/ai-worker` Integration Contract

Set `AI_SERVER_URL=http://<colleague-tailscale-ip>:8001` in `.env`. The server must expose:

1. **`GET /health`** → `{"ok": true}`
2. **`POST /analyze`** (`multipart/form-data`: `video` file, `guidelines` str) → `AnalysisReport` JSON (`shared/schemas.py`).
   - **Coordinate rule:** Convert VLM normalized coordinates (e.g. Gemma/Qwen `0..1000` `[ymin, xmin, ymax, xmax]`) into **proxy pixel `BBox(x, y, w, h)`** matching `proxy_width` × `proxy_height`.
3. **`POST /inpaint`** (`multipart/form-data`: `video` file, `mask` file, `product` file, `prompt` str) → `InpaintResponse` JSON (`shared/schemas.py`).
   - **Dimensions:** `video`, `mask`, and returned `video_b64` MP4 must all be **exact `832x480` @ `16fps`, `81` frames**.
   - **Mask & Alpha:** `video` is unmasked RGB; `mask` uses **white (`255`) = area to inpaint**, **black (`0`) = preserve**. Composite transparent `product` PNG alpha over a **white** background before passing as a Wan 2.1 VACE reference image.
   - **16 GB VRAM rule:** Do not keep Gemma/Qwen and Wan 2.1 VACE 1.3B resident in VRAM simultaneously—offload or unload the VLM before running `/inpaint` behind an `asyncio.Lock()`.

## Verification Suite

```powershell
.\.venv\Scripts\python.exe video-engine\test_tier1.py
.\.venv\Scripts\python.exe video-engine\test_workers.py
.\.venv\Scripts\python.exe video-engine\test_e2e.py
.\.venv\Scripts\python.exe app\smoke_test.py
```
