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
| Wan regenerated the whole frame | Crop mode: generate only around the mask, paste back through the mask (~4× faster) |
| Wan re-tinted the desk instead of adding the can | Hard mask + gray fill; mask box fitted to the sponsor image's shape |
| Sponsor PNG transparency became black in the Wan reference image | Composited on white (diffusers' reference canvas) |
| Short last window padded with copies; non-4k+1 windows cut instead of padded | Even full-length windows; pad up to 4k+1 |

## Website (2026-12-12 evening)

`web/` merges the two site iterations (React agent app + static site; the static site's look). Payments, budgets,
escrow and prices are removed everywhere. Studio is wired to the gateway API (upload, sponsors, jobs, SSE + polling,
result videos) with a demo mode that plays the Coca-Cola render when the gateway is offline. Build + 13 tests pass.
Checked against the live gateway: upload, brand-safety check (98) and plan work; the render step failed because the
heavy node on :8001 was restarted mid-job by another session. No cancel endpoint on the gateway: "Anulează" only
stops following the job. `seamly-web/` (a separate attempt, not merged) is not part of this.

## Known limits

- **Background placements can still cover the presenter in preview mode.** Qwen3-VL-8B names the right
  target ("wall behind the presenter, excluding the presenter") but draws the box too wide. With
  Grounded-SAM2 installed on the gateway, the mask comes from that text and excludes the person; the
  preview compositor just fills the box.
- **QA fails preview renders** — correctly: it compares a flat 2D paste against a photorealistic Wan prompt.
- **Wan 2.1 VACE 1.3B runs** (weights in `D:\LLM AI Models\Wan-AI\Wan2.1-VACE-1.3B-diffusers`, project `.venv`:
  torch 2.11 cu128, diffusers 0.43). Measured on the laptop RTX 3080 16 GB, 16 steps:
  - full frame 832×480: ~38 s per step → ~10 min per 5 s window → **~70 min for 30 s of video**;
  - **crop mode** (default now): only a box around the mask is generated (512×256 for the desk can),
    ~9 s per step → **10 s of video in 6 min 13 s** incl. model load. Outside the mask the frame keeps its original pixels.
- **What VACE needs to add an object:** a hard 0/1 mask with the masked pixels painted neutral gray. Given the
  original desk pixels it only re-tinted the desk (first test). The mask must also have the object's shape: a wide
  desk box turned the can into a wide grille. `vlm_director.fit_box_to_object` shrinks surface-object boxes to the
  sponsor image's proportions, bottom-centred.
- **Window length matters:** every 17–57-frame window drifted in colour/material within seconds; 81-frame
  windows stayed stable. `vace_runner` now spreads full 81-frame windows evenly over the chunk (10 s = 3 windows,
  ~40 frames of overlap; 3 min 45 s at 256×256). Colour then holds for 10 s, but **the label still melts** in later
  windows — 1.3B cannot keep a logo. User verdict on the cartoon test: quality bad.
- **Real brands → tracked composite, not generation** (`gateway/object_compositor.py`, OpenCV): the
  sponsor's own product image stands on a tracked surface point (LK optical flow + RANSAC similarity: move, scale,
  roll; people are rejected as outliers), with contact shadow, exposure following the surface, sun tint, softness
  and grain. ~13 fps on the laptop CPU. Tested on the user's real clip (`VID-20261207-WA0026.mp4`, 576×1024, 30 fps,
  18 cuts): holds in the 4.0–6.6 s shot; fails in the 0–4 s shot (whip-pan at the start, then locks onto the person).
  Not wired into the gateway routing yet; nothing occludes the product (no person mask).
- **2D photo → 3D product** (`tools/lathe_turntable.py`, OpenCV only, ~17 s for a 5 s 720×1280 clip on CPU): a round
  product (bottle, can) is a body of revolution, so its outline per row is spun into a 3D lathe and the photo wrapped
  on — logo pixel-exact. Baked lighting is estimated per angle, divided out and re-applied fixed to the camera; the
  front/back seam is cross-faded. Tested on a Coca-Cola glass bottle photo (335×597). Limits: back repeats the front
  print; soft double label at the 90° side view; glass is texture, no refraction; slight wobble at the base edge.
  Not yet used by `object_compositor.py` (which pastes the flat image).
- **Full-video worst case (2026-12-12), first try:** one reference frame + a whole-frame SIFT transform put the bottle
  at the foot of the *far* building and 3–5× too big, so it looked pasted; it also drifted and covered a head.
- **Rebuilt placement (`tools/place_round_product.py`):**
  - spot chosen on the near stone ledge in a clean frame (790), size from real references (16 cm steps, door, 1 m
    window grille): a 20 cm bottle is ~22 px there, not 80;
  - `track_anchor` follows only a 170×90 px patch of the ledge around the base (homography), with LK flow, SIFT
    re-acquisition, and a per-frame check: the warped patch must match the keyframe in texture (NCC) **and colour**
    (chromaticity) or the frame is dropped;
  - `bridge_gaps` carries the spot through pans/occlusion inside a take with camera motion, both ends pinned;
  - the video is 9 handheld takes (colour-histogram cuts), the spot is visible in takes 0, 1, 3, 5, 7.
  Result before occlusion: on the ledge, same spot in every take, right size.
- **14B GGUF never ran.** Only its 10 GB transformer is on disk (`D:\LLM AI Models\QuantStack\Wan2.1_14B_VACE-GGUF\`);
  VAE + text encoder missing (`prefetch_offline_weights.py`). Expect several times slower than 1.3B.
- Gateway accepts any local `video_path` from the UI and serves it back. Fine on a private LAN, not on the internet.

## Ideas discussed

- Frame interpolation (RIFE, e.g. `rife-ncnn-vulkan`): generate Wan at 8 fps, interpolate to the source
  fps. Halves Wan compute and removes the 16 fps → 24/30 fps judder. Game-only FSR 3 / DLSS frame
  generation cannot be used on video files (they need engine motion vectors and depth).
- Upscaling on the gateway: `realesrgan-ncnn-vulkan` (NVIDIA and AMD, single exe) is already detected by
  `upscale_compositor.py`.

### Website login (2026-12-12, late evening)
- `web/` login/signup/profile now use the real platform API (`api/auth.py`, run on **port 8002** next to the
  gateway on 8000). Before this the site accepted any password. Verified in the browser: wrong password rejected,
  right password logs in, session survives reload, profile save persists, logout, new account, duplicate email (409),
  deleted account's token logs the user out.
- Known limit: brands have no niche field in the API, so a brand's niche edit is kept only in the browser.
- Presentation account `brand@beachplease.demo` / `seamly123` (Beach, Please! Festival), seeded by `api/seed.py`
  (`_ensure_festival_brand`, also added to databases seeded earlier).
- Site examples (discover campaigns, home campaign rail, profile history, login proof) use Beach, Please!'s real
  sponsors from beach-please.ro/partners: Coca-Cola, Lidl, eMAG, OPPO, Essence, Takis, Fashion Days, Orange, Old Spice.
  Alcohol sponsors (Ursus, Jägermeister) left out on purpose: creator content, brand safety.

### Presentation video (2026-12-12, night)
- `presentation/`: Remotion project, ~86 s 1080p pitch video in the site's style (10 scenes incl. the team's SCOP
  goals and the Beach, Please! sponsor campaigns). Screenshots come from `scripts/capture.mjs` against the running
  site; the before/after uses `compare.mp4` halves (frame-locked). Soundtrack synced so its drop hits the before/after sweep. Rendered:
  `Downloads\Seamly-prezentare.mp4` (86 s, 1080p). See `presentation/README.md`.

### Creator & company import (2026-12-13)
- `api/creator_import.py` (see `docs/CREATOR_IMPORT.md`) crawled out from Selly and 5GANG on YouTube: **500 Romanian
  creators, 250 international creators, 200 Romanian companies, 150 international companies**, imported into
  `seamly.db` as unclaimed profiles (no login possible) and listed in `data/creators/*.json`. ~35 min with 16 workers;
  no YouTube rate limiting seen.
- Each creator has niche tags, hashtags, advertisers (regular = 2+ videos; 159 creators have some), an audience-age
  estimate from the niche, and their Instagram / TikTok / Facebook handles (614 with Instagram).
- Competitors of Beach, Please! / Selly's businesses (other festivals, ticketing, rival labels, Mamaia clubs) are
  excluded everywhere (`COMPETITOR`, researched list).
- Served by the platform API (`/partners`, `/brands`) and shown on the website's Discover pages (creators; companies
  under the campaign cards). Verified in the browser at desktop and phone width.
- Follower counts: 755 of 758 partners have real numbers (YouTube from the crawl or the public page, 555 Instagram,
  412 Facebook, 304 TikTok from public pages). The first import stored almost none: 16 parallel lookups timed out.
- Backup of the database before the import: `seamly.db.bak-before-import-*`.

### Chat, Studio brief and account security (2026-12-13)

- `/mesaje`: sponsor ↔ creator conversations, opened from the Discover cards ("Propune colaborare" / "Propune").
  The **Studio** button opens the brief: sponsor's product, placement type, requirements and photos; creator's video.
- Chat text is **end-to-end encrypted** in the browser (ECDH P-256 + AES-GCM); the password never reaches the server.
  Brief and files are not (the AI step must read them) and are served by signed, expiring links. Details: `docs/CHAT.md`.
- Accounts hardened: no default signing key, login lockout, emails hidden, owner checks on every write endpoint,
  private projects hidden from others.
- Verified in the browser with two fresh accounts (sign-up, message both ways, brief + photo + video, log out/in,
  phone layout); DB holds only ciphertext. Tests: `api/test_chat.py`, `web/src/__tests__/e2e.test.ts`.
- Notifications: in-app toasts, unread badge + tab title, system notifications while a Seamly tab is open (see `docs/CHAT.md`).
- Other devices: `https://radulaptop.tail147130.ts.net:8443` over Tailscale HTTPS (see `docs/CHAT.md`).
- **Not done yet:** password reset, claim flow for imported
  creators, the AI "Generează plasarea" step (Nano Banana).

### Gemini placement, chat generation, local agent (2026-12-13)

- Raul's Gemini cloud backend merged into the gateway (`docs/GEMINI_CLOUD.md`). Real runs on a 6 s clip: product
  stays on the same table and moves only with the camera; QA is honest (it flags garbled labels / soft edges).
  Fixed on the way: keyframes drifted between tables (now each keyframe edits from the previous edited one, plan
  names the physical object), and QA looked at a frame at 1 s where the product was not yet visible (now mid-chunk).
- Chat Studio brief → "Generează plasarea" → finished video in the conversation (`docs/CHAT.md`).
- Studio page works over the tailnet URL through the new `/gateway` Vite proxy; its progress timeline shows the
  cloud stages when the gateway reports `gemini_api`.
- Agent AI now answers with Qwen3 4B running locally in LM Studio (`docs/AGENT.md`); before it was scripted.
- `api/test_platform.py` used port 8000, which is the gateway's; moved to the API's 8002.

### Repo reorganized, one branch, brief translation (2026-12-13, night)

- Folders: `app/` → `api/`, `raul_gateway_8gb/` → `gateway/`, `radu_heavy_node_16gb_vram/` → `heavy_node/`,
  `video-engine/` → `engine/`, `adspot_finder.py` → `shared/`, extra requirements into their packages,
  `setup_models.ps1` → `scripts/`. Removed `frontend_contract/` (types live in `web/src/lib/`) and the stale root
  `openapi.json`. `docs/RADU_README.md` → `docs/HEAVY_NODE.md`; the old README → `docs/API.md`.
  **On another machine**: move git-ignored local folders by hand (`video-engine/envs|weights|bin` → `engine/`), and
  update personal start scripts (`uvicorn api.main:app`, `gateway\gateway_server.py`, `heavy_node\server.py`).
- The site's demo clips were git-ignored (`*.mp4`), so a fresh clone had no demo video; they are now committed,
  re-encoded to ~10 MB.
- `main` is the only branch (fast-forward of `integration`).
- Gateway: the local model turns the brief into an English prompt; catalog routing fixed for English briefs.
- Agent: told "the brief is ready" as the last message; before, the 4B model sometimes contradicted the page.
- Found: the Gemini Omni route regenerates motion between keyframes (lip sync lost); see `docs/GEMINI_CLOUD.md`.

### Full Gemini Interactions API upgrade (2026-12-13, late night)

- Replaced the abandoned `keyframe_track` workaround with the proper Gemini Interactions API pipeline (`docs/GEMINI_CLOUD.md`):
  - `engine/dispatcher.py`: Full Nano Banana on `POST /v1beta/interactions` (`gemini-nano-banana-3` → `gemini-nano-banana-2.1` → `gemini-3-pro-image` → `gemini-3.1-flash-image`) with matched `aspect_ratio`, `2K`/`4K` `image_size`, configurable `thinking_level`, multi-reference fusion, and multi-turn `previous_interaction_id` chaining.
  - `engine/omni_video.py`: `ask_neon` migrated to Interactions API (Gemini 4 Neon → Argon → 3.8 Flash); added official Gemini Files API resumable upload + cleanup (`upload_video_file`, `delete_gemini_file`) and direct uploaded-video editing (`render_omni_video_edit`) pairing each ≤ 15 s source video window with its Full Nano Banana 3 `2K` visual anchor + sponsor reference image(s).
  - `gateway/gemini_cloud.py` & `gateway/gateway_server.py`: default `GEMINI_VIDEO_ROUTE=video_edit` (no silent fallback to low-quality workarounds; optional `GEMINI_VIDEO_ROUTE=keyframe_bridge` kept cleanly upgraded).
  - Offline test suite: `tests/test_gemini_pipeline.py` (zero paid API calls; ready for live test with Raul).
