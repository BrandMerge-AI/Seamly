/**
 * Drop-in TypeScript Client for the React / Next.js / Vite Frontend Team
 * Usage:
 *   const api = new SponsorVideoClient("http://192.168.137.1:8000");
 *   const uploaded = await api.uploadFile(videoFile);
 *   const job = await api.createJob({
 *     video_file_id: uploaded.file_id,
 *     audience: { event_or_venue: "Main Festival Stage", female_ratio: 0.78, male_ratio: 0.22, interests: ["beauty", "pop"] }
 *   });
 *   const stop = api.streamProgress(job.job_id, (evt) => console.log(evt.percent, evt.message));
 */

import type {
  CreateJobRequest,
  HealthResponse,
  UploadResponse,
  JobProgressEvent,
  JobStatusResponse,
  SponsorAsset,
} from "./api_types";

export class SponsorVideoClient {
  private baseUrl: string;

  constructor(gatewayBaseUrl: string = "http://127.0.0.1:8000") {
    this.baseUrl = gatewayBaseUrl.replace(/\/+$/, "");
  }

  get gatewayUrl(): string {
    return this.baseUrl;
  }

  async checkHealth(timeoutMs = 4000): Promise<HealthResponse> {
    const res = await fetch(`${this.baseUrl}/api/health`, { signal: AbortSignal.timeout(timeoutMs) });
    if (!res.ok) throw new Error(`Gateway health failed: ${res.status}`);
    return res.json();
  }

  async listSponsors(): Promise<SponsorAsset[]> {
    const res = await fetch(`${this.baseUrl}/api/sponsors`);
    if (!res.ok) throw new Error(`Failed to fetch sponsors: ${res.status}`);
    const data = await res.json();
    return data.sponsors;
  }

  sponsorImageUrl(sponsorId: string): string {
    return `${this.baseUrl}/api/sponsors/${encodeURIComponent(sponsorId)}/image`;
  }

  /** Upload an .mp4 creator video or a .png sponsor product/logo */
  async uploadFile(file: File): Promise<UploadResponse> {
    const res = await fetch(`${this.baseUrl}/api/upload`, {
      method: "POST",
      headers: {
        "Content-Type": file.type || "application/octet-stream",
        "X-Filename": file.name,
      },
      body: file,
    });
    if (!res.ok) throw new Error(`Upload failed: ${await res.text()}`);
    return res.json();
  }

  async createJob(request: CreateJobRequest): Promise<JobStatusResponse> {
    const res = await fetch(`${this.baseUrl}/api/jobs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    });
    if (!res.ok) throw new Error(`Create job failed: ${await res.text()}`);
    return res.json();
  }

  async getJob(jobId: string): Promise<JobStatusResponse> {
    const res = await fetch(`${this.baseUrl}/api/jobs/${encodeURIComponent(jobId)}`);
    if (!res.ok) throw new Error(`Get job failed: ${res.status}`);
    return res.json();
  }

  /** Subscribe to live Server-Sent Events (SSE) progress updates (`0% -> 100%`) */
  streamProgress(
    jobId: string,
    onEvent: (evt: JobProgressEvent) => void,
    onError?: (err: Event) => void
  ): () => void {
    const es = new EventSource(`${this.baseUrl}/api/jobs/${encodeURIComponent(jobId)}/events`);
    es.onmessage = (msg) => {
      try {
        const parsed: JobProgressEvent = JSON.parse(msg.data);
        onEvent(parsed);
        if (parsed.stage === "completed" || parsed.stage === "failed") {
          es.close();
        }
      } catch {
        // ignore keepalive comments
      }
    };
    if (onError) es.onerror = onError;
    return () => es.close();
  }

  /** Resolve relative media URLs returned by `job.urls` to full playable `<video src=...>` URLs */
  resolveMediaUrl(relativeOrFullUrl: string): string {
    if (relativeOrFullUrl.startsWith("http")) return relativeOrFullUrl;
    return `${this.baseUrl}${relativeOrFullUrl}`;
  }
}
