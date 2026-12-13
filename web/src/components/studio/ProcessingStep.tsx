import React from 'react';
import { motion } from 'framer-motion';
import { AlertTriangle, Check, Loader2, X } from 'lucide-react';
import { STAGE_LABELS, TIMELINE_2D, TIMELINE_3D, TIMELINE_CLOUD, type Stage } from '../../lib/gateway';

export interface Progress {
  stage: Stage | 'uploading';
  percent: number;
  message: string;
  seen: Stage[];
}

export const ProcessingStep: React.FC<{
  progress: Progress;
  twoD: boolean;
  cloud?: boolean;
  demo: boolean;
  error: string;
  onCancel: () => void;
  onRetry: () => void;
  onDemo: () => void;
}> = ({ progress, twoD, cloud, demo, error, onCancel, onRetry, onDemo }) => {
  const list = cloud ? TIMELINE_CLOUD : twoD || progress.seen.includes('cotracker3_2d_tracking') ? TIMELINE_2D : TIMELINE_3D;
  const curIdx = progress.stage === 'uploading' ? -1 : list.indexOf(progress.stage as Stage);
  const done = progress.stage === 'completed';
  const label = progress.stage === 'uploading' ? 'Încărcare video pe gateway' : STAGE_LABELS[progress.stage].label;

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_380px]">
      <section className="card relative overflow-hidden p-6 sm:p-8">
        <div className="pointer-events-none absolute -right-24 -top-24 h-72 w-72 rounded-full opacity-30 blur-3xl" style={{ background: 'var(--grad)' }} aria-hidden="true" />
        <p className="eyebrow">{demo ? 'Mod demo · simulare' : 'Procesare live'}</p>
        <div role="status" aria-live="polite" aria-atomic="true">
          <h2 className="mt-2 text-3xl font-bold sm:text-4xl">
            {error ? 'Procesarea s-a oprit' : label}
            {!error && !done && <span className="text-[var(--dim)]">…</span>}
          </h2>
          <p className="sr-only">{progress.percent}% finalizat</p>
        </div>

        <div className="mt-8 flex items-end justify-between font-mono">
          <span className="text-6xl font-bold tabular-nums sm:text-7xl">
            <span className="grad-text">{progress.percent}</span>
            <span className="text-2xl text-[var(--dim)]">%</span>
          </span>
        </div>
        <div
          className="mt-4 h-2.5 overflow-hidden rounded-full bg-white/[.06]"
          role="progressbar"
          aria-label="Progres procesare"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={progress.percent}
        >
          <motion.div
            className="relative h-full rounded-full"
            style={{ background: error ? '#f0506e' : 'var(--grad)' }}
            initial={false}
            animate={{ width: `${Math.max(progress.percent, 2)}%` }}
            transition={{ duration: 0.8, ease: [0.22, 1, 0.36, 1] }}
          >
            {!error && !done && <span className="absolute inset-0 animate-pulse bg-white/25" />}
          </motion.div>
        </div>

        <motion.p key={progress.message} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} className="mt-5 min-h-[3rem] break-words rounded-xl border border-[var(--line)] bg-black/30 p-3 font-mono text-xs text-[var(--muted)]">
          <span className="text-[var(--green)]">›</span> {error || progress.message}
        </motion.p>

        <div className="mt-6 flex flex-wrap gap-3">
          {error ? (
            <>
              <button type="button" className="btn btn-primary" onClick={onDemo}>Vezi demo</button>
              <button type="button" className="btn btn-ghost" onClick={onRetry}>Înapoi la brief</button>
            </>
          ) : (
            !done && (
              <button type="button" className="btn btn-ghost" onClick={onCancel}>
                <X size={16} aria-hidden="true" /> Anulează
              </button>
            )
          )}
        </div>
        {error && (
          <p className="mt-4 flex items-start gap-2 text-sm text-[var(--muted)]">
            <AlertTriangle size={16} className="mt-0.5 shrink-0 text-[#f5b544]" aria-hidden="true" />
            Dacă nodul GPU nu răspunde, demo-ul arată un rezultat real obținut anterior.
          </p>
        )}
      </section>

      <ol className="card p-5 sm:p-6" aria-label="Etape pipeline">
        {list.map((s, i) => {
          const state = error && i === curIdx ? 'fail' : done || i < curIdx ? 'done' : i === curIdx ? 'active' : 'todo';
          return (
            <li key={s} className="relative flex gap-4 pb-5 last:pb-0">
              {i < list.length - 1 && <span className="absolute left-[15px] top-8 h-[calc(100%-1.75rem)] w-px bg-[var(--line)]" aria-hidden="true">
                <motion.span className="block w-px origin-top" style={{ background: 'var(--grad)', height: '100%' }} initial={false} animate={{ scaleY: state === 'done' ? 1 : 0 }} transition={{ duration: 0.5 }} />
              </span>}
              <span
                className={`relative z-10 grid h-8 w-8 shrink-0 place-items-center rounded-full border text-xs font-mono transition-colors duration-500 ${
                  state === 'done' ? 'border-transparent bg-[var(--green)] text-black' : state === 'active' ? 'border-[var(--pink)] text-[var(--pink)]' : state === 'fail' ? 'border-[#f0506e] text-[#f0506e]' : 'border-[var(--line)] text-[var(--dim)]'
                }`}
              >
                {state === 'done' ? <Check size={15} aria-hidden="true" /> : state === 'active' ? <Loader2 size={15} className="animate-spin" aria-hidden="true" /> : state === 'fail' ? <X size={15} aria-hidden="true" /> : i + 1}
              </span>
              <div className={state === 'todo' ? 'opacity-50' : ''}>
                <p className="font-semibold leading-8">
                  {STAGE_LABELS[s].label}
                  <span className="sr-only">{state === 'done' ? ' – finalizat' : state === 'active' ? ' – în curs' : state === 'fail' ? ' – eșuat' : ''}</span>
                </p>
                <p className="-mt-1 text-xs text-[var(--dim)]">{STAGE_LABELS[s].hint}</p>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
};
