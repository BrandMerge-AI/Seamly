# Seamly: unified video pipeline (v1, 2026-12-12)

This is the end-to-end data flow for turning a creator's video into a sponsored version. It merges two codebases:
- **this repo** (Raul): `api/` (FastAPI, SQLite, auth, marketplace), `engine/` (proxy, Tier 1, Tier 2, splice; verified on the RTX 4070);
- **BrandMerge-AI/Seamly** (Radu): `heavy_node/` (Qwen3-VL planner + QA, Wan 2.1 VACE 1.3B), `shared/adspot_finder.py`,
  `gateway/` (a second gateway; since 2026-12-13 the one the website and the chat use).

## 0. Decisions (applied in this repo; D4's git merge still pending, see §7)

| # | Decision | Why |
|---|---|---|
| D1 | **One gateway: `api/` + `engine/`.** `gateway/gateway_server.py` is retired. | It duplicates `api/` with in-memory jobs, no DB, no auth, and accepts any local `video_path`. Its SAM 2/CoTracker/ESRGAN paths have only run in preview mode; ours are verified. |
| D2 | **Wire contract = the heavy node's existing JSON API** (`/v1/plan_and_comply`, `/v1/vace/inpaint`, `/v1/final_qa`). The gateway's `ai_client.py` adapts to it. | Radu's server works and was measured. Only one side has to change, and it's ours. |
| D3 | **Mock = Radu's server with `--vace-driver preview`.** `mock_ai_server/` is deleted. | The preview driver does a 2D composite, and the planner falls back to a heuristic plan when LM Studio is missing. Same endpoints, zero drift. |
| D4 | **One repo: BrandMerge-AI/Seamly.** `shared/schemas.py` = both files concatenated (no name collides). | Both sides already import `shared.schemas`. |
| D5 | **Tier 2 chunk = 15 s = 241 frames @16 fps** (`VACE_FRAMES=241`). The heavy node splits it into 81-frame Wan windows itself. | Radu measured that 81-frame windows stay stable and that shorter ones drift. Fewer chunk seams. |
| D6 | **Real brand labels never go through Wan 1.3B.** | Radu's test: "the label still melts in later windows". Wan is for unlabelled or generic content (storefronts, props, ambience). Labels go to Tier 1 or Route 3. |

## 1. Machines

| | Gateway (Raul) | Heavy node (Radu) |
|---|---|---|
| GPU | RTX 4070 Laptop 8 GB | RTX 3080 Laptop 16 GB |
| Port | `:8000` (the UI talks **only** to this) | `:8001` (only the gateway calls it) |
| Holds | native videos, DB, all splicing/encoding | nothing persistent (temp work dir) |
| Models | CoTracker3, SAM 2.1-S, GroundingDINO, Real-ESRGAN x2, RIFE (Vulkan) | LM Studio planner/QA chosen by `VLM_MODEL` (Qwen 35B obliterated, `supergemma4-26b-uncensored-v2`, or the default `qwen/qwen3-vl-8b`; 16k ctx), Wan 2.1 VACE 1.3B (diffusers) |
| Link | Tailscale: `AI_SERVER_URL=http://100.x.y.z:8001` in `.env` | |

**Only 480p crops, JPEGs and one PNG cross the network. Native 4K never leaves the gateway.**

## 2. Overview

> Since 2026-12-13 the generative steps (C, E2, G) can run on the Gemini API instead of the heavy node, with
> everything else still local: see `docs/GEMINI_CLOUD.md`. The diagram below is the heavy-node route.

```mermaid
sequenceDiagram
  participant UI
  participant GW as Gateway :8000 (8 GB)
  participant HN as Heavy node :8001 (16 GB)
  UI->>GW: POST /projects/{id}/upload (native MP4)
  GW->>GW: B. 720p proxy, scene cuts, audio, storyboard, key frame
  GW->>HN: C. POST /v1/plan_and_comply (JSON, 0.3-2 MB)
  HN-->>GW: EditPlanJSON (span, bbox_norm, route, prompts, compliance)
  GW-->>UI: GET /projects/{id} -> analysis (segments, compliance)
  UI->>GW: D. POST /projects/{id}/edits (prompt; span/bbox/tier optional)
  alt tier1_planar
    GW->>GW: E1. CoTracker3 4 corners -> warp PNG at native res
  else tier2_inpaint, once per 15 s chunk
    GW->>GW: E2. SAM 2/DINO mask, crop -> 832x480 @16 fps
    GW->>HN: POST /v1/vace/inpaint (control + mask + product + anchor)
    HN-->>GW: same size, same frame count
    GW->>GW: color match -> ESRGAN -> RIFE -> feather into native
  end
  GW->>GW: F. splice + original audio (NVENC) -> new VideoVersion
  GW->>HN: G. POST /v1/final_qa (1 frame)
  HN-->>GW: FinalQAReport
  GW-->>UI: GET /jobs/{id} = ready; brand approves/rejects (H)
```

## 3. Stage by stage

| Stage | Where | Input | Output | Code | Status |
|---|---|---|---|---|---|
| A. Upload + proxy | GW | native MP4 (CFR, 8-bit SDR) | `v1_source.mp4`, 720p proxy (never upscaled) | `pipeline.process_upload`, `proxy.py` | done |
| B. Scene analysis | GW, CPU | 720p proxy (same frames/timestamps as native) | `video_summary`, `scenes_summary`, 4x3 storyboard JPEG, key frame JPEG, ≤16 candidate frames (surface_object only) | `engine/planner.py` → `shared/adspot_finder.py` | done |
| C. Plan + compliance | HN, Qwen3-VL | §4.1 | `EditPlanJSON`, stored, then mapped to our `AnalysisReport` (§5) | `vlm_director.plan_and_check_compliance`, `pipeline.process_upload` | done |
| D. Edit request | UI → GW | `POST /projects/{id}/edits` (unchanged API) | `EditJob` | `main.create_edit` | done |
| E1. Tier 1 planar | GW | native slice, proxy slice, proxy bbox, RGBA PNG | edited native slice | `tier1_planar.py` | done |
| E2. Tier 2 generative | GW + HN | per chunk: §4.2 | edited native slices | `tier2_composite.run_tier2_range` + `ai_client.vace_inpaint` | done |
| E3. Route 3, tracked composite | GW, CPU | native slice, anchor point, product PNG, person mask | edited native slice | Radu's `object_compositor.py`, `person_mask.py`, `tools/place_round_product.py` | phase 2, not wired |
| F. Splice | GW | source + edited slices | new `VideoVersion` (+ proxy), original audio untouched | `slicer.splice` | done |
| G. QA | HN, Qwen3-VL | §4.3 | `FinalQAReport` stored on the job | `vlm_director.run_final_qa`, `pipeline.process_edit` | done |
| H. Review | UI → GW | approve/reject | version state | `/versions/{id}/approve`, `/versions/{id}/reject` | done |

**When does planning run?** At upload, if the project has a campaign, which every project created by accepting a proposal does.
A project with no campaign skips C, and its edits must give `start_sec`/`end_sec`/`bbox_*` explicitly.

**Routing** (the plan's `routing_pipeline` applies unless the request sets `tier`):

| `placement_category` | Route | Why |
|---|---|---|
| `flat_signage` (screen, wall sign, box front) | Tier 1 `tier1_planar` | pixel-exact logo, about 9 s |
| `apparel_logo` | Tier 1 | logo must stay readable (approximation on cloth) |
| `surface_object` with a real label (can, bottle) | Route 3 when wired; until then Tier 2 + warn | D6 |
| `background_store`, generic props, ambience | Tier 2 `tier2_inpaint` | needs real generation |

`cotracker_2d_fast` ⇔ `tier1_planar`, `wan21_vace_3d` ⇔ `tier2_inpaint`.

## 4. Wire contract (gateway → heavy node), JSON, base64 for binaries

### 4.1 `POST /v1/plan_and_comply` (timeout 240 s)

| Field | Value / source on the gateway |
|---|---|
| `job_id` | `str(EditJob.id)` of the upload/analysis job |
| `video_summary` | `asdict(adspot_finder.probe_video(native))` (native W×H, fps, duration) |
| `scenes_summary` | `[asdict(s) for s in build_continuous_scenes(...)]` |
| `sponsor` | `SponsorAsset` built from Campaign + Brand (§6) |
| `audience` | `AudienceContext` built from the partner's social accounts (§6) |
| `audience_match_note` | `""` (the sponsor is the campaign; there's no catalog matching in the main flow) |
| `adspot_duration` | `"auto"` |
| `chunk_size_sec` | `15` |
| `storyboard_jpeg_b64` | `render_storyboard_sheet(...)`, about 200 KB |
| `key_frame_jpeg_b64`, `key_frame_time_sec` | frame from the middle of the best scene, **taken from the 720p proxy** (see R1) |
| `candidate_frames` | `surface_object` only: ≤16 × `{frame_index, time_sec, jpeg_b64}` from the proxy |
| ~~`video_path`~~ | never sent: it's a path on the other machine |
| **new** `brand_guidelines` | `Project.brand_guidelines` (Radu: feed it to the compliance prompt; `SponsorAsset` has no field for it) |
| **new** `reference_image_png_b64` | product PNG (Radu: use it in place of `sponsor.reference_image_path`, which doesn't exist on the HN) |

Response: `EditPlanJSON` (`shared/schemas.py`). Stored raw in `VideoVersion.analysis["plan"]`, then mapped (§5).

### 4.2 `POST /v1/vace/inpaint` (connect timeout 10 s, read timeout none), one call per chunk, in order

| Field | Value |
|---|---|
| `job_id`, `chunk_id` | `str(edit_job_id)`, `f"c{i:03d}"` |
| `control_video_b64` | native crop (`plan_crop`) scaled to **832×480 @16 fps, exactly N=`VACE_FRAMES` frames**, H.264 CRF 10, **unmasked RGB** (the HN paints gray itself) |
| `mask_b64` + `mask_is_video: true` | same geometry and N; **white 255 = generate, black 0 = keep**; SAM 2 per frame or a feathered box |
| `brand_ref_png_b64` | product PNG, RGBA fine (the HN flattens it onto white) |
| `prev_last_frame_png_b64` | last frame of chunk i-1's **returned** video, only if chunk i uses the same crop box; else `""` |
| `mask_bbox_norm` | union of the mask in the 832×480 crop, normalized `[x1,y1,x2,y2]` (only the preview driver uses it) |
| `vace_prompt` / `negative_prompt` | edit prompt (default `plan.vace_inpaint_prompt`) / `plan.vace_negative_prompt` |
| `width`, `height`, `fps` | `832`, `480`, `16` |

Response `{job_id, chunk_id, driver_used, edited_video_480p_b64}`: **same W×H and same N frames as sent.**
The gateway checks this with ffprobe (a mismatch fails the job) and stores `driver_used` on the `EditJob`
(`preview_compositor…` means no Wan ran, and the UI must not call that output "AI-generated").

### 4.3 `POST /v1/final_qa` (timeout 120 s, never blocks delivery)

`{job_id, brand_name, placement_category, vace_prompt, driver_used, sample_frame_jpg_b64}`. The sample frame is the
middle of the edited span in the new version, downscaled to ≤1280 px. Response `FinalQAReport` goes on the `EditJob`.
If QA fails or doesn't answer, record `manual_review`. The brand's approve/reject stays the real gate.

## 5. Rules both sides rely on

- **R1 Coordinates.** Everything the HN returns in pixels refers to the **key frame it was sent** (the 720p proxy).
  `mask_bbox_norm` → our `BBox`: `x=round(x1·pw)`, `y=round(y1·ph)`, `w=round((x2−x1)·pw)`, `h=round((y2−y1)·ph)`
  (pw, ph = proxy size). Radu to confirm `SurfacePlacement.base_xy/height_px` use key-frame pixels, not `video_summary` W×H.
- **R2 Plan → `AnalysisReport`** (the shape the frontend already reads stays the same): `compliant = compliance.approved`,
  `issues = detected_risks + existing_competitor_logos`, one `Segment(start=adspot_start_sec, end=adspot_end_sec,
  bbox=R1(mask_bbox_norm), label=grounded_sam2_prompt, suggested_tier=routing, confidence=brand_safety_score/100)`.
  `grounded_sam2_prompt` is also the GroundingDINO text when `bbox` is omitted.
- **R3 Not approved** → analysis is `ready` with `compliant=false`. `POST /edits` without an explicit span returns 409.
- **R4 Frames.** Tier 2 chunks are consecutive with no gap. The HN puts the anchor into frame 0 inside the mask, which
  gives a 1-frame (62 ms) hold at each chunk seam. Accepted for v1.
- **R5 One GPU job on the HN at a time.** The gateway wraps **every** HN call (plan, inpaint, QA) in one `HEAVY_LOCK`.
  Today `RENDER_LOCK` covers only edits, so an upload's plan call could reload Qwen-VL while Wan is running and run out of VRAM.
  The HN unloads LM Studio models before Wan (`vram_guard.ensure_vram_for_wan21`).
- **R6 Color/alpha.** Product PNG is RGBA. Tier 1 uses the alpha; the HN flattens onto white for the VACE reference. The gateway
  color-matches the returned crop (ridge regression) before compositing.
- **R8 Planner model.** Any LM Studio model works (the gateway never sees which). It must have **vision** (LM Studio
  type `vlm`, i.e. a GGUF loaded with its mmproj) for mask boxes, surface placement and QA. A text-only model
  still plans and checks compliance, but guesses the box blind. `/health` shows `planner_model` and `planner_has_vision`.
  Models bigger than VRAM: `LMS_GPU_OFFLOAD=auto` (or a ratio) and a longer `LMS_TIMEOUT_SEC`.
- **R7 Honesty.** `driver_used`, plan fallback (`brand_safety_score: 0`, "NOT checked") and QA `manual_review`
  pass through to the API unchanged. Scores are never raised.

## 6. Our DB → heavy-node objects

**`SponsorAsset`** (from `Campaign` + brand `User`):
`sponsor_id=f"campaign-{id}"`, `brand_name=brand.handle_or_company or display_name`, `campaign_title=title`,
`category="custom"`, `placement_mode=Campaign.placement_mode` **(new column, default `surface_object`)**,
`prefer_pipeline` from the routing table, `default_prompt=f"{product_name}: {description}"`, `grounding_target_hint=""`
(the planner fills it), `real_height_cm=Campaign.product_real_height_cm` **(new column, nullable)**, `reference_image_path=""`.

**`AudienceContext`** (from the partner's `PartnerProfile` + `SocialAccount.audience_demographics`, follower-weighted):
`female_ratio=Σ gender_split.female/100`, `male_ratio` likewise, `age_bracket=` the largest `age_brackets` key,
`location_city=PartnerProfile.location`, `interests=[PartnerProfile.niche, Campaign.niche]`, `event_or_venue=""`.

## 7. Status and what's left

**Done (verified locally with the heavy node in `preview` mode, no LM Studio):** `test_e2e.py` (4K, 2 chunks with anchor,
44 dB outside the edit), `smoke_test.py` (upload → plan → AI-picked Tier 2 → Tier 1 → QA → approve/reject),
`test_platform.py` (+ §6 mapping).
- Gateway: `ai_client.py` (§4, `HEAVY_LOCK`), `planner.py` (stage B, R1/R2), `pipeline.py` (plan at upload, QA after
  edits, `driver_used`), R3 in `main.py`, DB columns + migrations, `VACE_FRAMES=241`, `mock_ai_server/` deleted.
- Heavy node (Radu, review these 3 changes): `SponsorAsset.brand_guidelines` in the planner prompt;
  `reference_image_png_b64` in `/v1/plan_and_comply`; **bug fix**: with LM Studio offline, `plan_and_check_compliance`
  raised before its fallback `try` (HTTP 500) and now returns the "NOT checked" heuristic plan as documented.
- Link: `docs/CONNECT.md`, `scripts/heavy_node_setup.ps1`, `scripts/connect_heavy_node.ps1`.

**Left**
1. Git (D4): done. Merged (Raul's history + Radu's `origin/main`; Radu's README kept as `docs/HEAVY_NODE.md`), and on
   2026-12-13 `integration` was fast-forwarded into `main`, the only branch now. The gateway stayed: the website's
   Studio page and the chat both run on it (`docs/GEMINI_CLOUD.md`); `frontend_contract/` was removed (its types
   live in `web/src/lib/`).
2. Radu: confirm R1 (pixel space of `SurfacePlacement`); time one real 241-frame chunk (budget < 10 min).
3. Route 3 (tracked composite) is not wired (Q2).
4. Frontend: answered by Q1 below (the web app uses the gateway's `/api/jobs` and the platform API).

## 8. Open questions

- **Q1** ~~Which API is the frontend coding against?~~ Answered: the gateway's `/api/jobs` (Studio, chat) and the
  platform API (`api/`: accounts, discover, chat, agent). Types: `web/src/lib/api_types.ts`, `web/src/lib/gateway.ts`.
- **Q2** Route 3 (tracked composite: real label, pixel-exact): wire it before the demo, or demo labels only through Tier 1?
- **Q3** Expected Tier 2 time: about 6 min per 10 s (Radu, crop mode, 16 steps) plus about 30 s on the gateway. A live demo needs a pre-rendered fallback.
