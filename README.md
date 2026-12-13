# Seamly — Backend & 4K Video Engine

Brand × content-partner collaboration backend and 4K-preserving AI video editing pipeline (any length, up to `3840x2160`).

## Repo Layout

- `app/` — FastAPI backend (`:8000`), SQLite DB (`seamly.db`), background render queue, `/storage` HTTP `206` Range static video server, OpenAPI docs at `/docs`.
- `video-engine/` — Frame-exact FFmpeg/NVENC slicer & splicer, 720p proxy builder, Tier 1 planar tracker/warper, Tier 2 localized `832x480` VACE crop-and-composite pipeline, and isolated 8 GB VRAM GPU worker dispatcher (`workers/`).
- `shared/schemas.py` — Shared contract between `app/`, `video-engine/`, and the 16 GB heavy node.
- `radu_heavy_node_16gb_vram/` + `adspot_finder.py` — Radu's heavy node (Qwen3-VL planner/QA + Wan 2.1 VACE 1.3B, `:8001`) and scene analyzer. Run with `--vace-driver preview` locally as the stand-in (no Wan, no LM Studio needed).
- `docs/RADU_README.md`, `docs/ARCHITECTURE.md`, `docs/STATUS.md` — Radu's heavy-node and `adspot_finder.py` docs. `raul_gateway_8gb/` is the placement gateway the Studio page and the chat use (Gemini API route: `docs/GEMINI_CLOUD.md`).
- `docs/CHAT.md` — sponsor↔creator chat and in-chat generation; `docs/AGENT.md` — the local Qwen3 4B agent.
- `docs/PIPELINE.md` — end-to-end data flow and wire contract; `docs/CONNECT.md` — linking the two laptops; `scripts/` — SSH setup/tunnel.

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
# Terminal 1: heavy node stand-in (preview = 2D composite, heuristic plan). For Radu's real one use
#   .\scripts\connect_heavy_node.ps1 instead (docs/CONNECT.md): same http://127.0.0.1:8001 through an SSH tunnel.
.\.venv\Scripts\python.exe radu_heavy_node_16gb_vram\server.py --host 127.0.0.1 --port 8001 --vace-driver preview

# Terminal 2: Seamly Backend API (Swagger UI at http://127.0.0.1:8000/docs)
.\.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000
```

## Frontend Integration Notes (`/docs`)

- **Auth & Demo Accounts (`/auth/*`):**
  - `POST /auth/register`, `POST /auth/login` (JSON `{email, password}` → `{access_token, token_type, user}`), `GET /auth/me`, `PATCH /auth/me`, plus OAuth2 `/auth/token` for Swagger's **Authorize** padlock.
  - `GET /auth/demo-accounts` lists pre-seeded Brand & Partner accounts (all using password `seamly123`).
  - Existing `/projects/*` routes accept `Authorization: Bearer <token>` optionally (auto-linking `brand_id`, `partner_id`, and `sender_user_id`), while still allowing unauthenticated `sender_role` calls so UI dev is never blocked.
- **Influencer Directory & Social Stats (`/partners/*`, `/socials/preview`):**
  - `GET /partners` supports `q`, `niche`, `platform` (`instagram` | `facebook` | `tiktok` | `youtube`), `min_followers`, `max_followers`, `min_engagement`, `max_rate_usd`, `verified_only`, and `sort_by`.
  - `POST /partners/{user_id}/socials` and `POST /partners/{user_id}/socials/refresh` fetch live stats via YouTube Data API v3 / Meta Graph / RapidAPI when keys are set in `.env`, or deterministic creator estimates otherwise.
- **Campaigns, Proposals & Dashboard (`/campaigns/*`, `/proposals/*`, `/analytics/overview`):**
  - Brands post briefs on `POST /campaigns`; partners apply or brands send direct invites on `POST /proposals`.
  - `POST /proposals/{proposal_id}/accept` marks the deal accepted and **automatically spawns a linked `Project`** pre-filled with the campaign's `brand_guidelines`.
- **CORS & Streaming:** `CORSMiddleware` allows all origins (`*`). Every `VideoVersion` returns `file_url` (native 4K) and `proxy_url` (`<=720p`) served from `/storage/...` with HTTP `206` Range scrubbing.
- **Polling:** `POST /projects/{id}/upload` and `POST /projects/{id}/edits` return an `EditJob` (`202 Accepted`). Poll `GET /jobs/{job_id}` until `status` is `"ready"` or `"failed"`.
- **Bounding Boxes (`POST /projects/{id}/edits`):**
  - `bbox_x`, `bbox_y`, `bbox_w`, `bbox_h` are **pixel coordinates on the `proxy_url` video** (see `analysis.proxy_width` × `analysis.proxy_height`, typically `1280x720`), **not** normalized `0..1` floats. Minimum size is `4x4` px.
  - Leave all four `bbox_*` fields **empty/omitted** to automatically use the overlapping AI analysis segment (or GroundingDINO text detection in `tier2_inpaint` when `USE_REAL_WORKERS=true`).
- **`mask_mode` (optional on `POST /projects/{id}/edits`, default `"auto"`):**
  - `"auto"`: SAM 2 object tracking with automatic static-box fallback when placing products onto empty surfaces.
  - `"dino"`: Locate `prompt` with GroundingDINO on frame 0, then track with SAM 2.
  - `"box"`: Clean 12px-feathered rectangular mask (recommended when inserting a product onto an empty table/wall/sky).
  - `"sam2"`: Force SAM 2 segmentation inside `bbox`.

## Heavy node (16 GB) contract

The gateway talks to `radu_heavy_node_16gb_vram/server.py` at `AI_SERVER_URL` (default `http://127.0.0.1:8001`, also what
the SSH tunnel provides) with JSON bodies, binaries base64:
`POST /v1/plan_and_comply` (at upload) → `POST /v1/vace/inpaint` (one call per Tier 2 chunk of `VACE_FRAMES` frames) →
`POST /v1/final_qa` (after each edit). Exact fields, coordinate/frame/mask rules and the GPU lock: **[docs/PIPELINE.md](docs/PIPELINE.md)**.

- `VideoVersion.analysis` keeps the `AnalysisReport` shape (proxy-pixel `segments`) and adds the raw plan under `analysis.plan`.
- `EditJob.driver_used` says what really generated the edit (`preview_compositor` = no Wan); `EditJob.qa` is the heavy node's QA report.
- `POST /campaigns` takes `placement_mode` (`surface_object` | `flat_signage` | `apparel_logo` | `background_store`) and `product_real_height_cm`.

## Verification Suite

```powershell
.\.venv\Scripts\python.exe video-engine\test_tier1.py
.\.venv\Scripts\python.exe video-engine\test_workers.py
.\.venv\Scripts\python.exe video-engine\test_e2e.py
.\.venv\Scripts\python.exe app\smoke_test.py
```
