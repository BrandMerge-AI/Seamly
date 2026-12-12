# Frontend Integration Guide (React / Next.js / Vite Team)

Your React app talks **only to Raul's Gateway URL** (`http://<RAUL_IP>:8000`). CORS (`*`), Server-Sent Events (`EventSource`), and HTML5 `<video>` byte-range scrubbing (`Accept-Ranges: bytes`) are enabled out of the box.

Copy [api_types.ts](api_types.ts) and [sponsor_client.ts](sponsor_client.ts) directly into your `src/lib/` folder!

---

## 3 Core Flows to Showcase in the Hackathon UI

### Flow A — Festival Demographic & Stage Auto-Targeting
Same pre-filmed festival stage video, two different audience profiles:

```typescript
const client = new SponsorVideoClient("http://127.0.0.1:8000");

// 1) Upload raw creator / festival video once
const { file_id } = await client.uploadFile(videoFile);

// 2A) Female-dominant stage -> Auto-selects "Victoria's Secret & Beauty Lounge" storefront in background!
const femaleStageJob = await client.createJob({
  video_file_id: file_id,
  audience: {
    event_or_venue: "Untold Festival - Pop Main Stage",
    location_city: "Cluj-Napoca",
    female_ratio: 0.76,
    male_ratio: 0.24,
    interests: ["beauty", "makeup", "fashion"],
  },
});

// 2B) Male-dominant stage -> Auto-selects "Nexus Pro Gaming & Esports Store" in background!
const maleStageJob = await client.createJob({
  video_file_id: file_id,
  audience: {
    event_or_venue: "Festival Esports & Bass Arena",
    location_city: "Cluj-Napoca",
    female_ratio: 0.20,
    male_ratio: 0.80,
    interests: ["gaming", "esports", "tech"],
  },
});
```

### Flow B — Custom Creator-Sponsor Match ("Soda Can on Desk" or "Logo on Shirt", even >30s!)

```typescript
const logoUpload = await client.uploadFile(brandPngFile);

const customJob = await client.createJob({
  video_file_id: file_id,
  brand_name: "RedPeak Energy",
  brand_request: "Put a frosty crimson energy drink can with condensation on the right side of the wooden desk",
  brand_image_file_id: logoUpload.file_id,
  adspot_duration: "auto", // Automatically covers >30s continuous scenes via 15s + 15s + ... chunks (set chunk_size_sec to change)
});
```

### Flow C — Live Progress Bar + Side-by-Side Before/After Video Player

```typescript
client.streamProgress(customJob.job_id, async (evt) => {
  setProgress(evt.percent);
  setStageLabel(evt.message);

  if (evt.stage === "completed") {
    const finalJob = await client.getJob(customJob.job_id);
    setBeforeVideoUrl(client.resolveMediaUrl(finalJob.urls.original_video));
    setAfterVideoUrl(client.resolveMediaUrl(finalJob.urls.customized_video));
    setPreviewCardUrl(client.resolveMediaUrl(finalJob.urls.placement_preview_jpg));
    setComplianceScore(finalJob.edit_plan?.compliance.brand_safety_score);
    setQaScore(finalJob.final_qa?.visual_quality_score);
  }
});
```
