/**
 * TypeScript API Contracts for the React / Next.js / Vite Frontend Team
 * Connects solely to Raul's 8 GB Main Gateway (`http://<RAUL_GATEWAY_IP>:8000`)
 */

export interface AudienceContext {
  /** e.g. "Untold Festival - Main Stage" or "Creator Studio Podcast" */
  event_or_venue?: string;
  /** e.g. "Cluj-Napoca", "Bucharest" */
  location_city?: string;
  /** 0.0 .. 1.0 (e.g. 0.78 => Female-dominant stage -> Beauty / Victoria's Secret store) */
  female_ratio?: number;
  /** 0.0 .. 1.0 (e.g. 0.80 => Male-dominant stage -> Nexus Pro Gaming store) */
  male_ratio?: number;
  age_bracket?: string;
  /** e.g. ["beauty", "fashion", "festival"] or ["gaming", "esports"] */
  interests?: string[];
  time_of_day?: string;
}

export interface SponsorAsset {
  sponsor_id: string;
  brand_name: string;
  campaign_title: string;
  category: "beauty_fashion" | "gaming_tech" | "beverage" | "apparel" | "custom";
  placement_mode: "background_store" | "surface_object" | "apparel_logo" | "flat_signage";
  prefer_pipeline: "wan21_vace_3d" | "cotracker_2d_fast";
  default_prompt: string;
  grounding_target_hint: string;
  target_segments: string[];
  interest_tags: string[];
  reference_image_path?: string;
  /** Physical product height in cm (used to derive true pixel height for surface_object placements) */
  real_height_cm?: number | null;
  disallowed_content?: string[];
  brand_guidelines?: string;
}

/** `GET /api/health` (gateway is up when this resolves; heavy node may still be offline). */
export interface HealthResponse {
  gateway_status: string;
  role: string;
  engines: Record<string, string>;
  heavy_16gb_node_url: string;
  heavy_16gb_node: { status: string; error?: string; [k: string]: unknown };
  active_jobs_count: number;
}

/** `POST /api/upload` (raw body + `X-Filename` header). */
export interface UploadResponse {
  file_id: string;
  path: string;
  filename: string;
  size_bytes: string;
}

export interface CreateJobRequest {
  /** Returned by `POST /api/upload`, or an absolute path to a demo video on Raul's gateway */
  video_file_id?: string;
  video_path?: string;
  /** Optional explicit sponsor ID from `GET /api/sponsors`; omit to let Audience Algorithm auto-target! */
  sponsor_id?: string;
  /** Optional free-form brand prompt ("Put a frosty red cola can on the desk" / "Victoria's Secret pop-up store in background") */
  brand_request?: string;
  brand_name?: string;
  /** Optional uploaded brand product/logo PNG (`file_id` from `POST /api/upload`) */
  brand_image_file_id?: string;
  /** Absolute path on the gateway (alternative to `brand_image_file_id`) */
  brand_image_path?: string;
  /** Real product height in cm for custom surface placements */
  real_height_cm?: number;
  /** Festival / Stage / Demographic signals for dynamic audience-based sponsor targeting */
  audience?: AudienceContext;
  /** "auto" (full continuous matching scene, even >30s!) or explicit seconds e.g. "30", "75", "90" */
  adspot_duration?: string | number;
  /** Iterative macro-batch size in seconds (default 15 -> loops 15s + 15s + ... until done) */
  chunk_size_sec?: number;
  /** "auto" | "wan21_vace_3d" | "cotracker_2d_fast" */
  pipeline_mode?: "auto" | "wan21_vace_3d" | "cotracker_2d_fast";
}

export interface JobProgressEvent {
  job_id: string;
  timestamp: number;
  stage:
    | "queued"
    | "audience_matching"
    | "scene_analysis"
    | "vlm_compliance_and_planning"
    | "grounded_sam2_masking"
    | "cotracker3_2d_tracking"
    | "wan21_vace_inpainting"
    | "realesrgan_differential_upscale"
    | "audio_splice"
    | "final_vlm_qa"
    | "completed"
    | "failed";
  percent: number;
  message: string;
  urls?: JobMediaUrls;
  final_qa?: FinalQAReport;
}

export interface JobMediaUrls {
  status: string;
  events_sse: string;
  original_video: string;
  customized_video: string;
  placement_preview_jpg: string;
}

export interface ComplianceReport {
  approved: boolean;
  brand_safety_score: number;
  detected_risks: string[];
  existing_competitor_logos: string[];
  notes: string;
}

export interface FinalQAReport {
  qa_passed: boolean;
  visual_quality_score: number;
  brand_visibility_score: number;
  temporal_seam_notes: string;
  recommended_action: "deliver" | "fallback_2d_overlay" | "retry_higher_guidance" | "manual_review";
}

export interface SizeReference {
  name: string;
  real_height_cm: number;
  measured_px: number;
  bbox_norm: number[];
  px_per_cm: number;
}

export interface SurfacePlacement {
  key_frame_index: number;
  key_frame_time_sec: number;
  base_xy: [number, number];
  height_px: number;
  product_real_height_cm: number;
  surface_description: string;
  size_references: SizeReference[];
  scale_reasoning: string;
}

export interface JobStatusResponse {
  job_id: string;
  status: "queued" | "running" | "completed" | "failed";
  stage: JobProgressEvent["stage"];
  percent: number;
  message: string;
  sponsor_matched: SponsorAsset | null;
  audience_match_note: string;
  edit_plan: {
    routing_pipeline: "wan21_vace_3d" | "cotracker_2d_fast";
    placement_category: string;
    adspot_start_sec: number;
    adspot_end_sec: number;
    total_duration_sec: number;
    grounded_sam2_prompt: string;
    mask_bbox_norm: [number, number, number, number];
    vace_inpaint_prompt: string;
    editorial_reasoning: string;
    compliance: ComplianceReport;
    surface_placement?: SurfacePlacement | null;
    chunks_30s: Array<{
      chunk_id: string;
      chunk_index: number;
      total_chunks: number;
      start_sec: number;
      end_sec: number;
      duration_sec: number;
    }>;
  } | null;
  final_qa: FinalQAReport | null;
  urls: JobMediaUrls;
  error: string | null;
}
