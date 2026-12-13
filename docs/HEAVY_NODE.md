# Seamly — sponsor placement in already-filmed video

Two-laptop pipeline + React UI contract. Architecture, model choices and known limits: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/STATUS.md](docs/STATUS.md).

## Run the pipeline

Needs Python 3.11+, `ffmpeg`/`ffprobe` on PATH, `pip install numpy Pillow requests`.

```powershell
# 16 GB laptop (LM Studio running on :1234 with qwen/qwen3-vl-8b downloaded)
python heavy_node/server.py --vace-driver preview      # 'preview' = no Wan, 2D composite; 'diffusers' = real Wan 2.1 VACE

# Raul's laptop (the UI talks only to this one)
python gateway/gateway_server.py --heavy-node-url http://<16gb-laptop-ip>:8001
```

Then `POST /api/jobs` with `{"video_path": "...", "sponsor_id": "citrus_spark_soda"}` or an `audience` block
(e.g. `{"female_ratio": 0.78, "male_ratio": 0.22, "event_or_venue": "Main Festival Stage"}`) and follow
`GET /api/jobs/<id>/events` (SSE). Ad-spots are cut into 15 s chunks by default (`chunk_size_sec`).
Frontend types and client: [`web/src/lib/gateway.ts`](../web/src/lib/gateway.ts), [`web/src/lib/api_types.ts`](../web/src/lib/api_types.ts).

---

## Single-video analyzer (`shared/adspot_finder.py`)

### Dynamic Brand Placement & Iterative 30s Multi-Chunk Video Analyzer (`Gemma 26B` -> `Wan 2.1 VACE`)

Analyzes **short and long videos** using your local **Gemma 26B** model on **LM Studio** to find the best continuous scene for **any custom brand request** (e.g. *"put a soda can on a desk"*, *"put a logo on the speaker's shirt"*, *"add a glowing sign on the background wall"*), slices ad-spots **longer than 30s into iterative `30s + 30s + ...` chunks** until the entire ad-spot is covered, exports **Wan 2.1 VACE** inpainting masks & placement previews, and re-stitches all edited chunks back into the video while **preserving 100% of the original speech/lip-sync audio**.

---

## Key Capabilities

1. **Overcomes LM Studio's Lack of Direct Video Support**
   - Single-pass `FFmpeg` + `NumPy` audio FFT (`dBFS` loudness, `300–3400 Hz` human speech activity, `silencedetect` pauses) + `scdet` shot-cut detection + streaming RGB visual telemetry (camera stability, motion, lighting, color palette, sharpness) + annotated `4x3` Storyboard Contact Sheets.
   - Supports 3 LM Studio vision modes automatically:
     - **Zero-Swap Scene Telemetry (Default)**: Keeps text-only Gemma 26B GGUFs (`supergemma4-26b-uncensored-v2`) resident in 16 GB VRAM with zero model swapping.
     - **Hybrid VLM Captioner (`--vision-helper auto`)**: Uses an installed LM Studio VLM (e.g. `qwen/qwen3-vl-8b`) to visually inspect storyboard tiles for desks, shirts, walls, etc., before Gemma 26B decides placement.
     - **Direct Vision**: Automatically sends storyboard images directly to Gemma 26B if loaded with an `mmproj` vision projector (`type: "vlm"`).

2. **Arbitrary Brand Requests + Iterative `30s + 30s + ...` Multi-Chunking (>30s Ad-Spots)**
   - Segments the video into continuous camera scenes and matches the brand's request.
   - If the matching scene (or `--adspot-duration 75`) is **75 seconds**, it slices the span iteratively into **`chunk_001` (30s) + `chunk_002` (30s) + `chunk_003` (15s)** (repeating `--chunk-size 30` again and again until finished).
   - Each chunk receives frame-chained continuity (`chain_from_previous_chunk_output`), a feathered binary **Wan 2.1 VACE inpainting mask (`vace_mask_wan21.png`)**, and a visual **`placement_preview.jpg`**.

3. **Audio-Preserving Multi-Chunk Re-Stitcher (`--replace-chunks`)**
   - Replaces the video pixels across `[adspot_start .. adspot_end]` with your Wan 2.1 VACE edited 30s chunks while muxing the **original untouched host audio track** over the full video so dialogue and lip-sync never break.

---

## Usage Examples

```powershell
# Example 1: Put a soda can on a desk across the full matching continuous scene (auto >30s multi-chunking!)
python -m shared.adspot_finder "C:\path\to\podcast.mp4" `
  --brand-request "Put a cold red citrus soda can with condensation on the right side of the wooden studio desk" `
  --brand-image "C:\path\to\brand_can.png"

# Example 2: Put a logo on a speaker's shirt for an explicit 75-second ad-spot (generates 30s + 30s + 15s chunks)
python -m shared.adspot_finder "C:\path\to\creator.mp4" `
  --brand-request "Place a minimalist white geometric brand logo on the speaker's dark t-shirt chest" `
  --adspot-duration 75

# Optional: inspect actual pixels with your installed LM Studio VLM (e.g. qwen/qwen3-vl-8b) before Gemma 26B
python -m shared.adspot_finder "C:\path\to\creator.mp4" `
  --brand-request "Put an energy drink can on the table" `
  --vision-helper auto
```

### Re-Stitching Wan 2.1 VACE Edited Chunks Back Into the Full Video

After Wan 2.1 VACE outputs each edited chunk (`chunks/chunk_001/wan21_edited_chunk.mp4`, `chunk_002/wan21_edited_chunk.mp4`, ...):

```powershell
# Re-stitch all edited 30s chunks into the full video while keeping 100% original audio & lip-sync:
python -m shared.adspot_finder --replace-chunks --from-report ".\output\podcast_adspot\adspot_report.json"

# Or pass a custom folder / comma-separated list of edited chunk MP4s:
python -m shared.adspot_finder --replace-chunks "C:\path\to\edited_chunks_dir" --from-report ".\output\podcast_adspot\adspot_report.json"
```
