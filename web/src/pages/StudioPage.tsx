import React, { useEffect, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { AnimatePresence, MotionConfig, motion } from 'framer-motion';
import { Check, FlaskConical } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { GatewayBar, useGateway } from '../components/studio/GatewayBar';
import { UploadStep, type LocalVideo } from '../components/studio/UploadStep';
import { BriefStep, emptyBrief, type Brief } from '../components/studio/BriefStep';
import { ProcessingStep, type Progress } from '../components/studio/ProcessingStep';
import { ResultStep, type Result } from '../components/studio/ResultStep';
import type { CreateJobRequest, JobProgressEvent, JobStatusResponse } from '../lib/api_types';
import { DEMO, DEMO_SCRIPT, toPct, type Stage } from '../lib/gateway';

const STEPS = ['Video', 'Sponsor & public', 'Procesare', 'Rezultat'];
const START: Progress = { stage: 'queued', percent: 0, message: 'Pregătesc jobul…', seen: [] };

const demoResult = (): Result => ({
  demo: true,
  combined: DEMO.combined,
  original: DEMO.original,
  customized: DEMO.customized,
  preview: DEMO.poster,
  poster: DEMO.poster,
  brand: DEMO.brand,
  campaign: DEMO.campaign,
  placement: DEMO.placement,
  brandSafety: DEMO.brandSafety,
  qaVisual: DEMO.qaVisual,
  qaVisibility: null,
  note: DEMO.note,
  risks: [],
});

export const StudioPage: React.FC = () => {
  const gw = useGateway();
  // Router state from the AI agent (brief), the brands page (brand + placement) and the creators page (creator).
  const nav = (useLocation().state ?? {}) as Record<string, unknown>;
  const str = (k: string) => (typeof nav[k] === 'string' ? (nav[k] as string).trim() : '');
  const creator = str('creator').replace(/^@/, '');
  const [step, setStep] = useState(0);
  const [video, setVideo] = useState<LocalVideo | null>(null);
  const [brief, setBrief] = useState<Brief>(() =>
    emptyBrief([str('brief'), str('placement') && `Tip plasare: ${str('placement')}.`].filter(Boolean).join('\n'), str('brand')),
  );
  const [progress, setProgress] = useState<Progress>(START);
  const [demo, setDemo] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<Result | null>(null);
  const stopRef = useRef<() => void>(() => {});
  const top = useRef<HTMLDivElement>(null);

  useEffect(() => () => stopRef.current(), []);
  useEffect(() => {
    top.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, [step]);

  const advance = (stage: Stage | 'uploading', percent: number, message: string) =>
    setProgress((p) => {
      if (stage !== 'uploading' && stage !== 'failed' && percent < p.percent) return p; // SSE + poll can arrive out of order
      const seen = stage === 'uploading' || stage === 'failed' || p.seen.includes(stage) ? p.seen : [...p.seen, stage];
      return { stage: stage === 'failed' ? p.stage : stage, percent: stage === 'failed' ? p.percent : percent, message, seen };
    });

  const runDemo = () => {
    stopRef.current();
    setDemo(true);
    setError('');
    setResult(null);
    setProgress(START);
    setStep(2);
    const timers: number[] = [];
    let at = 0;
    DEMO_SCRIPT.forEach((s) => {
      timers.push(window.setTimeout(() => advance(s.stage, s.percent, s.message), at));
      at += s.ms;
    });
    timers.push(window.setTimeout(() => {
      setResult(demoResult());
      setStep(3);
    }, at + 700));
    stopRef.current = () => timers.forEach(clearTimeout);
  };

  const finish = (job: JobStatusResponse) => {
    const c = gw.client;
    const ep = job.edit_plan;
    setResult({
      demo: false,
      original: c.resolveMediaUrl(job.urls.original_video),
      customized: c.resolveMediaUrl(job.urls.customized_video),
      preview: c.resolveMediaUrl(job.urls.placement_preview_jpg),
      brand: job.sponsor_matched?.brand_name ?? (brief.brandName || 'Sponsor'),
      campaign: job.sponsor_matched?.campaign_title ?? '',
      placement: job.sponsor_matched?.placement_mode ?? ep?.placement_category ?? '',
      brandSafety: toPct(ep?.compliance?.brand_safety_score),
      qaVisual: toPct(job.final_qa?.visual_quality_score),
      qaVisibility: toPct(job.final_qa?.brand_visibility_score),
      note: job.audience_match_note || ep?.editorial_reasoning || '',
      risks: ep?.compliance?.detected_risks ?? [],
    });
    setStep(3);
  };

  const runReal = async () => {
    stopRef.current();
    setDemo(false);
    setError('');
    setResult(null);
    setProgress(START);
    setStep(2);
    let cancelled = false;
    let es: (() => void) | null = null;
    let poll = 0;
    const stop = () => {
      cancelled = true;
      es?.();
      window.clearInterval(poll);
    };
    stopRef.current = stop;
    const c = gw.client;
    try {
      advance('uploading', 0, `Încarc ${video!.file.name}…`);
      const up = await c.uploadFile(video!.file);
      const img = brief.mode === 'custom' && brief.image ? await c.uploadFile(brief.image) : null;
      if (cancelled) return;
      const req: CreateJobRequest = { video_file_id: up.file_id, pipeline_mode: brief.pipeline, adspot_duration: 'auto' };
      if (brief.mode === 'catalog') {
        if (brief.sponsorId) req.sponsor_id = brief.sponsorId;
      } else {
        req.brand_name = brief.brandName.trim();
        req.brand_request = brief.request.trim();
        if (img) req.brand_image_file_id = img.file_id;
      }
      if (brief.audienceOn) {
        req.audience = {
          event_or_venue: brief.venue.trim() || undefined,
          location_city: brief.city.trim() || undefined,
          female_ratio: brief.female / 100,
          male_ratio: (100 - brief.female) / 100,
          interests: brief.interests,
        };
      }
      const job = await c.createJob(req);
      if (cancelled) return;
      advance(job.stage, job.percent, job.message);

      let settled = false;
      const onState = async (s: Pick<JobProgressEvent, 'stage' | 'percent' | 'message'>) => {
        if (cancelled || settled) return;
        advance(s.stage, s.percent, s.message);
        if (s.stage === 'completed' || s.stage === 'failed') {
          settled = true;
          stop();
          const final = await c.getJob(job.job_id).catch(() => null);
          if (s.stage === 'failed') setError(final?.error || s.message);
          else if (final) finish(final);
          else setError('Jobul s-a terminat, dar nu am putut citi rezultatul.');
        }
      };
      es = c.streamProgress(job.job_id, onState);
      // The SSE stream has no history replay and may drop; poll as a safety net.
      poll = window.setInterval(() => {
        c.getJob(job.job_id).then(onState, () => {});
      }, 3000);
    } catch (e) {
      if (!cancelled) setError(e instanceof Error ? e.message : String(e));
    }
  };

  const cancel = () => {
    stopRef.current();
    setStep(1);
  };
  const restart = () => {
    stopRef.current();
    setResult(null);
    setDemo(false);
    setStep(0);
  };

  return (
    <PageShell>
      <MotionConfig reducedMotion="user">
        <div ref={top} className="container-x scroll-mt-28 pb-24 pt-28 sm:pt-32">
          <header className="flex flex-col gap-5 md:flex-row md:items-end md:justify-between">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <p className="eyebrow">Studio · demo live</p>
                {creator && <span className="chip font-mono !text-[.7rem]">Clip de la @{creator}</span>}
              </div>
              <h1 className="mt-2 text-4xl font-bold leading-[1.05] tracking-tight sm:text-5xl">
                Produsul intră <span className="grad-text">în cadru</span>.
              </h1>
              <p className="mt-3 max-w-xl text-[var(--muted)]">Încarci un video deja filmat, alegi sponsorul, iar AI-ul îl integrează natural: lumină, ocluzie și sunet neatinse.</p>
            </div>
            <GatewayBar {...gw} onDemo={runDemo} demoDisabled={step === 2} />
          </header>

          <nav aria-label="Pași" className="mt-10">
            <ol className="grid grid-cols-4 gap-2">
              {STEPS.map((s, i) => {
                const reachable = i < step && step !== 2 && !(i === 2);
                return (
                  <li key={s}>
                    <button
                      type="button"
                      disabled={!reachable}
                      onClick={() => setStep(i)}
                      aria-current={i === step ? 'step' : undefined}
                      className="group w-full text-left disabled:cursor-default"
                    >
                      <span className="block h-1 overflow-hidden rounded-full bg-white/[.07]">
                        <motion.span className="block h-full rounded-full" style={{ background: 'var(--grad)' }} initial={false} animate={{ width: i <= step ? '100%' : '0%' }} transition={{ duration: 0.6 }} />
                      </span>
                      <span className={`mt-2 flex items-center gap-1.5 font-mono text-[.65rem] uppercase tracking-[.14em] sm:text-xs ${i === step ? 'text-[var(--ink)]' : 'text-[var(--dim)]'} ${reachable ? 'group-hover:text-[var(--ink)]' : ''}`}>
                        {i < step ? <Check size={12} className="text-[var(--green)]" aria-hidden="true" /> : <span>0{i + 1}</span>}
                        <span className="hidden sm:inline">{s}</span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ol>
            <p className="mt-2 font-mono text-xs text-[var(--muted)] sm:hidden">{STEPS[step]}</p>
          </nav>

          {demo && (
            <motion.div initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} className="glass mt-6 flex items-center gap-3 rounded-2xl px-4 py-3 text-sm" role="note">
              <FlaskConical size={18} className="shrink-0 text-[var(--green)]" aria-hidden="true" />
              <span>
                <strong>Mod demo.</strong> <span className="text-[var(--muted)]">Etapele sunt simulate; rezultatul e un video real procesat anterior de Seamly.</span>
              </span>
            </motion.div>
          )}

          <div className="mt-8">
            <AnimatePresence mode="wait">
              <motion.div key={step} initial={{ opacity: 0, y: 18, filter: 'blur(6px)' }} animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }} exit={{ opacity: 0, y: -12, filter: 'blur(6px)' }} transition={{ duration: 0.45, ease: [0.22, 1, 0.36, 1] }}>
                {step === 0 && (
                  <>
                    <UploadStep video={video} onChange={setVideo} onNext={() => setStep(1)} />
                    {!video && (
                      <p className="mt-4 text-center text-sm text-[var(--muted)]">
                        Nu ai un video la îndemână?{' '}
                        <button type="button" className="font-semibold text-[var(--ink)] underline decoration-[var(--pink)] underline-offset-4" onClick={runDemo}>
                          Vezi demo-ul Seamly
                        </button>
                      </p>
                    )}
                  </>
                )}
                {step === 1 && (
                  <BriefStep client={gw.client} online={gw.online === 'online'} brief={brief} onChange={setBrief} onBack={() => setStep(0)} onStart={() => (gw.online === 'online' && video ? runReal() : runDemo())} />
                )}
                {step === 2 && <ProcessingStep progress={progress} twoD={!demo && brief.pipeline === 'cotracker_2d_fast'} cloud={!demo && gw.health?.engines?.backend === 'gemini_api'} demo={demo} error={error} onCancel={cancel} onRetry={() => setStep(1)} onDemo={runDemo} />}
                {step === 3 && result && <ResultStep r={result} onRestart={restart} />}
              </motion.div>
            </AnimatePresence>
          </div>
        </div>
      </MotionConfig>
    </PageShell>
  );
};
