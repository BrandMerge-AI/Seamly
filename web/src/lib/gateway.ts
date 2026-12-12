import type { JobProgressEvent } from './api_types';

export type Stage = JobProgressEvent['stage'];
export type PipelineMode = 'auto' | 'wan21_vace_3d' | 'cotracker_2d_fast';

const KEY = 'seamly.gatewayUrl';
export const DEFAULT_GATEWAY_URL: string = import.meta.env.VITE_GATEWAY_URL || 'http://127.0.0.1:8000';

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
  queued: { label: 'În coadă', hint: 'Jobul așteaptă un slot pe gateway' },
  audience_matching: { label: 'Potrivire sponsor–public', hint: 'Alegem brandul potrivit audienței' },
  scene_analysis: { label: 'Analiză scenă', hint: 'Cadre, tăieturi de scenă, vorbire' },
  vlm_compliance_and_planning: { label: 'Siguranță brand & alegere loc', hint: 'VLM verifică riscurile și alege suprafața' },
  grounded_sam2_masking: { label: 'Urmărire suprafață & ocluzie', hint: 'Mască video Grounded-SAM 2' },
  cotracker3_2d_tracking: { label: 'Urmărire suprafață 2D', hint: 'CoTracker3, compoziție planară rapidă' },
  wan21_vace_inpainting: { label: 'Compoziție generativă', hint: 'Wan 2.1 VACE integrează produsul' },
  realesrgan_differential_upscale: { label: 'Upscale diferențial', hint: 'Doar zona editată, peste cadrele originale' },
  audio_splice: { label: 'Reasamblare video', hint: 'Audio original 100% păstrat' },
  final_vlm_qa: { label: 'QA final', hint: 'Verificare vizuală post-render' },
  completed: { label: 'Gata', hint: 'Videoul personalizat e pregătit' },
  failed: { label: 'Eșuat', hint: 'Procesarea s-a oprit' },
};

const COMMON_HEAD: Stage[] = ['audience_matching', 'scene_analysis', 'vlm_compliance_and_planning'];
export const TIMELINE_3D: Stage[] = [...COMMON_HEAD, 'grounded_sam2_masking', 'wan21_vace_inpainting', 'realesrgan_differential_upscale', 'audio_splice', 'final_vlm_qa'];
export const TIMELINE_2D: Stage[] = [...COMMON_HEAD, 'cotracker3_2d_tracking', 'audio_splice', 'final_vlm_qa'];

/** Demo result: a real earlier run shipped in /public/demo. */
export const DEMO = {
  original: '/demo/original.mp4',
  customized: '/demo/customized.mp4',
  poster: '/demo/poster.jpg',
  brand: 'Coca-Cola',
  campaign: 'Sticlă Coca-Cola pe pervazul de piatră',
  placement: 'surface_object',
  brandSafety: 96,
  qaVisual: 91,
  note: 'Sticla de Coca-Cola a fost așezată pe pervazul de piatră dintr-un video de telefon de 31 s; restul cadrului și sunetul au rămas neatinse.',
};

/** Timed fake run (~10 s) over the real 3D stage list. */
export const DEMO_SCRIPT: Array<{ stage: Stage; percent: number; message: string; ms: number }> = [
  { stage: 'queued', percent: 2, message: 'Job pus în coadă (demo).', ms: 500 },
  { stage: 'audience_matching', percent: 8, message: 'Sponsor ales: Coca-Cola, potrivire cu publicul general.', ms: 900 },
  { stage: 'scene_analysis', percent: 18, message: 'Scanez 31 s de video: 1 scenă continuă, fără tăieturi.', ms: 1400 },
  { stage: 'vlm_compliance_and_planning', percent: 32, message: 'Siguranță brand 96/100. Loc ales: pervazul de piatră din dreapta.', ms: 1700 },
  { stage: 'grounded_sam2_masking', percent: 46, message: 'Mască video pentru pervaz + ocluzie (mână, umbre).', ms: 1500 },
  { stage: 'wan21_vace_inpainting', percent: 62, message: 'Generez sticla în 5 s înlănțuite, cu lumina scenei.', ms: 1800 },
  { stage: 'realesrgan_differential_upscale', percent: 78, message: 'Upscale doar pe zona editată, peste cadrele originale.', ms: 1000 },
  { stage: 'audio_splice', percent: 88, message: 'Reasamblez video cu audio original 100%.', ms: 700 },
  { stage: 'final_vlm_qa', percent: 94, message: 'QA vizual 91/100. Livrare aprobată.', ms: 900 },
  { stage: 'completed', percent: 100, message: 'Gata: Coca-Cola integrat în 31 s.', ms: 0 },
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
