import type { JobProgressEvent } from './api_types';

export type Stage = JobProgressEvent['stage'];
export type PipelineMode = 'auto' | 'wan21_vace_3d' | 'cotracker_2d_fast';

const KEY = 'seamly.gatewayUrl';
// Over HTTPS (Tailscale serve) the gateway is reached through Vite's /gateway proxy on the same address.
export const DEFAULT_GATEWAY_URL: string = import.meta.env.VITE_GATEWAY_URL
  || (location.protocol === 'https:' ? '/gateway' : 'http://127.0.0.1:8000');

export function loadGatewayUrl(): string {
  try {
    return localStorage.getItem(KEY) || DEFAULT_GATEWAY_URL;
  } catch {
    return DEFAULT_GATEWAY_URL;
  }
}

export function saveGatewayUrl(url: string): void {
  try {
    if (url === DEFAULT_GATEWAY_URL) localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, url);
  } catch {
    /* private mode: keep in memory only */
  }
}

/** Friendly Romanian labels for the gateway's real stage enum (gateway_server.py `_emit_progress`). */
export const STAGE_LABELS: Record<Stage, { label: string; hint: string }> = {
  queued: { label: 'În coadă', hint: 'Pregătim procesarea clipului' },
  audience_matching: { label: 'Potrivire sponsor–public', hint: 'Alegem brandul potrivit audienței' },
  scene_analysis: { label: 'Analiză scenă', hint: 'Cadre, tăieturi de scenă, vorbire' },
  vlm_compliance_and_planning: { label: 'Siguranță brand & alegere loc', hint: 'Verificăm riscurile și alegem suprafața potrivită' },
  grounded_sam2_masking: { label: 'Urmărire suprafață & ocluzie', hint: 'Detectăm suprafața și mișcarea' },
  cotracker3_2d_tracking: { label: 'Urmărire suprafață 2D', hint: 'Urmărire suprafață și compoziție rapidă' },
  wan21_vace_inpainting: { label: 'Compoziție generativă', hint: 'Integrăm produsul în lumina și mișcarea scenei' },
  realesrgan_differential_upscale: { label: 'Upscale diferențial', hint: 'Doar zona editată, peste cadrele originale' },
  audio_splice: { label: 'Reasamblare video', hint: 'Audio original 100% păstrat' },
  final_vlm_qa: { label: 'QA final', hint: 'Verificare vizuală post-render' },
  completed: { label: 'Gata', hint: 'Videoul personalizat e pregătit' },
  failed: { label: 'Eșuat', hint: 'Procesarea s-a oprit' },
};

const COMMON_HEAD: Stage[] = ['audience_matching', 'scene_analysis', 'vlm_compliance_and_planning'];
export const TIMELINE_3D: Stage[] = [...COMMON_HEAD, 'grounded_sam2_masking', 'wan21_vace_inpainting', 'realesrgan_differential_upscale', 'audio_splice', 'final_vlm_qa'];
export const TIMELINE_2D: Stage[] = [...COMMON_HEAD, 'cotracker3_2d_tracking', 'audio_splice', 'final_vlm_qa'];
/** Gateway on the Gemini API (health engines.backend === 'gemini_api'): no local masking / upscale stages. */
export const TIMELINE_CLOUD: Stage[] = [...COMMON_HEAD, 'wan21_vace_inpainting', 'audio_splice', 'final_vlm_qa'];

/** Demo result shipped in /public/demo: compare.mp4 = original (left half) + AI result (right half), 15 s,
 *  one file so the before/after player is frame-locked. */
export const DEMO = {
  combined: '/demo/compare.mp4',
  original: '/demo/original.mp4',
  customized: '/demo/customized.mp4',
  poster: '/demo/poster.jpg',
  brand: 'Seamly',
  campaign: 'Logo Seamly pe bluza prezentatorului',
  placement: 'apparel_logo',
  brandSafety: 96,
  qaVisual: 91,
  note: 'Logo-ul Seamly a fost integrat pe bluza prezentatorului într-un clip de 15 s filmat la hackathon; urmează mișcarea și faldurile, iar restul cadrului și sunetul au rămas neatinse.',
};

/** Timed fake run (~10 s) over the real 3D stage list. */
export const DEMO_SCRIPT: Array<{ stage: Stage; percent: number; message: string; ms: number }> = [
  { stage: 'queued', percent: 2, message: 'Job pus în coadă (demo).', ms: 500 },
  { stage: 'audience_matching', percent: 8, message: 'Sponsor ales: Seamly, potrivire cu publicul hackathonului.', ms: 900 },
  { stage: 'scene_analysis', percent: 18, message: 'Scanez 15 s de video: o scenă continuă, cameră în mișcare.', ms: 1400 },
  { stage: 'vlm_compliance_and_planning', percent: 32, message: 'Siguranță brand 96/100. Loc ales: pieptul bluzei prezentatorului.', ms: 1700 },
  { stage: 'grounded_sam2_masking', percent: 46, message: 'Mască video pentru bluză + ocluzie (mâini, falduri).', ms: 1500 },
  { stage: 'wan21_vace_inpainting', percent: 62, message: 'Integrez logo-ul pe țesătură, cu lumina scenei.', ms: 1800 },
  { stage: 'realesrgan_differential_upscale', percent: 78, message: 'Upscale doar pe zona editată, peste cadrele originale.', ms: 1000 },
  { stage: 'audio_splice', percent: 88, message: 'Reasamblez video cu audio original 100%.', ms: 700 },
  { stage: 'final_vlm_qa', percent: 94, message: 'QA vizual 91/100. Livrare aprobată.', ms: 900 },
  { stage: 'completed', percent: 100, message: 'Gata: logo Seamly integrat în 15 s.', ms: 0 },
];

/** Gateway scores may be 0..1 or 0..100. */
export const toPct = (v: number | null | undefined): number | null =>
  v == null || Number.isNaN(v) ? null : Math.round(v <= 1 ? v * 100 : v);

export const PIPELINE_LABELS: Record<PipelineMode, string> = {
  auto: 'Auto',
  wan21_vace_3d: '3D generativ',
  cotracker_2d_fast: '2D rapid',
};

export const PLACEMENT_LABELS: Record<string, string> = {
  background_store: 'Magazin în fundal',
  surface_object: 'Obiect pe suprafață',
  apparel_logo: 'Logo pe haine',
  flat_signage: 'Afiș plat',
};
