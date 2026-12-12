import React, { useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { Columns2, Download, Pause, Play, RotateCcw, SplitSquareHorizontal, Volume2, VolumeX } from 'lucide-react';
import { PLACEMENT_LABELS } from '../../lib/gateway';
import { FrameLockedCompare } from '../FrameLockedCompare';

export interface Result {
  demo: boolean;
  /** One file: left half = original, right half = result. Frame-locked player. */
  combined?: string;
  original: string;
  customized: string;
  preview: string;
  poster?: string;
  brand: string;
  campaign: string;
  placement: string;
  brandSafety: number | null;
  qaVisual: number | null;
  qaVisibility: number | null;
  note: string;
  risks: string[];
}

const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

const Compare: React.FC<{ r: Result }> = ({ r }) => {
  const before = useRef<HTMLVideoElement>(null);
  const after = useRef<HTMLVideoElement>(null);
  const [split, setSplit] = useState(50);
  const [side, setSide] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState(true);
  const [t, setT] = useState(0);
  const [dur, setDur] = useState(0);
  const [ratio, setRatio] = useState(9 / 16);

  // `after` is the master clock; `before` follows it, checked on every decoded frame (not only on timeupdate).
  const sync = () => {
    const a = after.current, b = before.current;
    if (a && b && Math.abs(a.currentTime - b.currentTime) > 0.034) b.currentTime = a.currentTime;
  };
  useEffect(() => {
    const a = after.current as (HTMLVideoElement & { requestVideoFrameCallback?: (cb: () => void) => number; cancelVideoFrameCallback?: (h: number) => void }) | null;
    if (!a?.requestVideoFrameCallback || r.combined) return;
    let h = 0, alive = true;
    const cb = () => { if (!alive) return; sync(); h = a.requestVideoFrameCallback!(cb); };
    h = a.requestVideoFrameCallback(cb);
    return () => { alive = false; a.cancelVideoFrameCallback?.(h); };
  }, [r.combined]);
  const toggle = () => {
    const a = after.current, b = before.current;
    if (!a || !b) return;
    if (a.paused) {
      sync();
      a.play().catch(() => {});
      b.play().catch(() => {});
    } else {
      a.pause();
      b.pause();
    }
  };
  const seek = (v: number) => {
    if (after.current) after.current.currentTime = v;
    if (before.current) before.current.currentTime = v;
    setT(v);
  };
  useEffect(() => {
    if (before.current) before.current.muted = true; // one audio track only
  }, []);

  if (r.combined) return <CombinedCompare r={r} />;

  const vidCls = side ? 'relative w-full h-full object-contain bg-black rounded-2xl' : 'absolute inset-0 w-full h-full object-contain bg-black';

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex gap-2 font-mono text-[.7rem] uppercase tracking-[.16em]">
          <span className="chip">Înainte</span>
          <span className="chip !text-[var(--ink)]" style={{ borderColor: 'var(--green)' }}>După · {r.brand}</span>
        </div>
        <button type="button" className="chip hover:text-[var(--ink)]" onClick={() => setSide((s) => !s)} aria-pressed={side}>
          {side ? <SplitSquareHorizontal size={14} aria-hidden="true" /> : <Columns2 size={14} aria-hidden="true" />}
          {side ? 'Glisor' : 'Unul lângă altul'}
        </button>
      </div>

      <div
        className={side ? 'grid grid-cols-2 gap-2 sm:gap-3' : 'relative mx-auto w-full overflow-hidden rounded-2xl bg-black select-none'}
        style={side ? undefined : { aspectRatio: String(ratio), maxHeight: '72vh', maxWidth: `calc(72vh * ${ratio})` }}
      >
        <div className={side ? 'relative mx-auto w-full' : 'contents'} style={side ? { aspectRatio: String(ratio) } : undefined}>
          <video
            ref={after}
            src={r.customized}
            poster={r.poster}
            playsInline
            muted={muted}
            preload="auto"
            className={vidCls}
            onLoadedMetadata={(e) => {
              setDur(e.currentTarget.duration);
              if (e.currentTarget.videoWidth) setRatio(e.currentTarget.videoWidth / e.currentTarget.videoHeight);
            }}
            onTimeUpdate={(e) => {
              setT(e.currentTarget.currentTime);
              sync();
            }}
            onPlay={() => setPlaying(true)}
            onPause={() => setPlaying(false)}
            onWaiting={() => before.current?.pause()}
            onPlaying={() => { sync(); before.current?.play().catch(() => {}); }}
            onEnded={() => before.current?.pause()}
            onClick={toggle}
          />
        </div>
        <div className={side ? 'relative mx-auto w-full -order-1' : 'contents'} style={side ? { aspectRatio: String(ratio) } : undefined}>
          <video
            ref={before}
            src={r.original}
            poster={r.poster}
            playsInline
            muted
            preload="auto"
            className={vidCls}
            style={side ? undefined : { clipPath: `inset(0 ${100 - split}% 0 0)` }}
            aria-hidden="true"
            onClick={toggle}
          />
        </div>
        {!side && (
          <>
            <div className="pointer-events-none absolute inset-y-0 w-0.5 bg-white shadow-[0_0_20px_rgba(255,255,255,.6)]" style={{ left: `${split}%` }} aria-hidden="true">
              <span className="glass absolute left-1/2 top-1/2 grid h-10 w-10 -translate-x-1/2 -translate-y-1/2 place-items-center rounded-full text-xs font-bold">⟷</span>
            </div>
            <input
              type="range"
              min={0}
              max={100}
              value={split}
              onChange={(e) => setSplit(+e.target.value)}
              aria-label="Glisor înainte / după"
              aria-valuetext={`${split}% înainte`}
              className="absolute inset-0 h-full w-full cursor-ew-resize opacity-0"
              onDoubleClick={toggle}
            />
          </>
        )}
      </div>

      <div className="glass flex items-center gap-3 rounded-full px-3 py-2">
        <button type="button" className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-[var(--pink)] text-white" onClick={toggle} aria-label={playing ? 'Pauză' : 'Redă ambele videouri'}>
          {playing ? <Pause size={16} aria-hidden="true" /> : <Play size={16} aria-hidden="true" />}
        </button>
        <input type="range" min={0} max={dur || 0} step={0.05} value={t} onChange={(e) => seek(+e.target.value)} aria-label="Poziție în video" aria-valuetext={`${fmt(t)} din ${fmt(dur)}`} className="min-w-0 flex-1 accent-[var(--green)]" />
        <span className="shrink-0 font-mono text-xs tabular-nums text-[var(--muted)]">{fmt(t)} / {fmt(dur)}</span>
        <button type="button" className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-[var(--muted)] hover:text-[var(--ink)]" onClick={() => setMuted((m) => !m)} aria-label={muted ? 'Pornește sunetul' : 'Oprește sunetul'}>
          {muted ? <VolumeX size={16} aria-hidden="true" /> : <Volume2 size={16} aria-hidden="true" />}
        </button>
      </div>
    </div>
  );
};

const CombinedCompare: React.FC<{ r: Result }> = ({ r }) => {
  const v = useRef<HTMLVideoElement>(null);
  const [split, setSplit] = useState(50);
  const [side, setSide] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState(true);
  const [t, setT] = useState(0);
  const [dur, setDur] = useState(0);
  const toggle = () => { const e = v.current; if (e) (e.paused ? e.play().catch(() => {}) : e.pause()); };
  const seek = (x: number) => { if (v.current) v.current.currentTime = x; setT(x); };
  const ratio = side ? 9 / 8 : 9 / 16;

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex gap-2 font-mono text-[.7rem] uppercase tracking-[.16em]">
          <span className="chip">Înainte</span>
          <span className="chip !text-[var(--ink)]" style={{ borderColor: 'var(--green)' }}>După · {r.brand}</span>
        </div>
        <button type="button" className="chip hover:text-[var(--ink)]" onClick={() => setSide((x) => !x)} aria-pressed={side}>
          {side ? <SplitSquareHorizontal size={14} aria-hidden="true" /> : <Columns2 size={14} aria-hidden="true" />}
          {side ? 'Glisor' : 'Unul lângă altul'}
        </button>
      </div>
      <div className="relative mx-auto w-full select-none overflow-hidden rounded-2xl bg-black" style={{ aspectRatio: String(ratio), maxHeight: '72vh', maxWidth: `calc(72vh * ${ratio})` }}>
        <FrameLockedCompare
          ref={v}
          src={r.combined!}
          poster={r.poster}
          split={split}
          mode={side ? 'side' : 'split'}
          muted={muted}
          loop={false}
          className="absolute inset-0"
          label={`Comparație înainte și după, ${r.brand}`}
          onTime={(x, d) => { setT(x); if (d) setDur(d); }}
          onPlayState={setPlaying}
        />
        {!side && (
          <>
            <div className="pointer-events-none absolute inset-y-0 w-0.5 bg-white shadow-[0_0_20px_rgba(255,255,255,.6)]" style={{ left: `${split}%` }} aria-hidden="true">
              <span className="glass absolute left-1/2 top-1/2 grid h-10 w-10 -translate-x-1/2 -translate-y-1/2 place-items-center rounded-full text-xs font-bold">⟷</span>
            </div>
            <input type="range" min={0} max={100} value={split} onChange={(e) => setSplit(+e.target.value)} aria-label="Glisor înainte / după" aria-valuetext={`${split}% înainte`} className="absolute inset-0 h-full w-full cursor-ew-resize opacity-0" onDoubleClick={toggle} />
          </>
        )}
      </div>
      <div className="glass flex items-center gap-3 rounded-full px-3 py-2">
        <button type="button" className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-[var(--pink)] text-white" onClick={toggle} aria-label={playing ? 'Pauză' : 'Redă comparația'}>
          {playing ? <Pause size={16} aria-hidden="true" /> : <Play size={16} aria-hidden="true" />}
        </button>
        <input type="range" min={0} max={dur || 0} step={1 / 24} value={t} onChange={(e) => seek(+e.target.value)} aria-label="Poziție în video" aria-valuetext={`${fmt(t)} din ${fmt(dur)}`} className="min-w-0 flex-1 accent-[var(--green)]" />
        <span className="shrink-0 font-mono text-xs tabular-nums text-[var(--muted)]">{fmt(t)} / {fmt(dur)}</span>
        <button type="button" className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-[var(--muted)] hover:text-[var(--ink)]" onClick={() => setMuted((m) => !m)} aria-label={muted ? 'Pornește sunetul' : 'Oprește sunetul'}>
          {muted ? <VolumeX size={16} aria-hidden="true" /> : <Volume2 size={16} aria-hidden="true" />}
        </button>
      </div>
    </div>
  );
};

const Gauge: React.FC<{ label: string; value: number; color: string; delay?: number }> = ({ label, value, color, delay = 0 }) => {
  const R = 42, C = 2 * Math.PI * R;
  return (
    <figure className="flex flex-col items-center gap-2 text-center" role="img" aria-label={`${label}: ${value} din 100`}>
      <div className="relative h-28 w-28">
        <svg viewBox="0 0 100 100" className="h-full w-full -rotate-90" aria-hidden="true">
          <circle cx="50" cy="50" r={R} fill="none" stroke="rgba(255,255,255,.08)" strokeWidth="8" />
          <motion.circle cx="50" cy="50" r={R} fill="none" stroke={color} strokeWidth="8" strokeLinecap="round" strokeDasharray={C} initial={{ strokeDashoffset: C }} animate={{ strokeDashoffset: C * (1 - value / 100) }} transition={{ duration: 1.2, delay, ease: [0.22, 1, 0.36, 1] }} />
        </svg>
        <span className="absolute inset-0 grid place-items-center font-mono text-2xl font-bold">{value}</span>
      </div>
      <figcaption className="text-xs text-[var(--muted)]">{label}</figcaption>
    </figure>
  );
};

export const ResultStep: React.FC<{ r: Result; onRestart: () => void }> = ({ r, onRestart }) => {
  const gauges = [
    ['Siguranță brand', r.brandSafety, 'var(--green)'],
    ['QA vizual', r.qaVisual, 'var(--pink)'],
    ['Vizibilitate brand', r.qaVisibility, '#8b7cff'],
  ].filter((g): g is [string, number, string] => g[1] != null);

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
      <section className="card self-start p-3 sm:p-5">
        <Compare r={r} />
      </section>

      <aside className="grid content-start gap-4">
        <div className="card p-5">
          <p className="eyebrow" style={{ color: 'var(--green)' }}>Sponsor integrat</p>
          <p className="mt-1 text-2xl font-bold">{r.brand}</p>
          {r.campaign && <p className="text-sm text-[var(--muted)]">{r.campaign}</p>}
          {r.placement && <span className="chip mt-3 font-mono !text-[.68rem]">{PLACEMENT_LABELS[r.placement] ?? r.placement}</span>}
          {r.note && <p className="mt-3 text-sm leading-relaxed text-[var(--muted)]">{r.note}</p>}
          {r.risks.length > 0 && <p className="mt-2 text-xs text-[#f5b544]">Riscuri semnalate: {r.risks.join(', ')}</p>}
        </div>

        {gauges.length > 0 && (
          <div className="card flex flex-wrap justify-around gap-4 p-5">
            {gauges.map(([l, v, c], i) => <Gauge key={l} label={l} value={v} color={c} delay={0.15 * i} />)}
          </div>
        )}

        {r.preview && (
          <figure className="card overflow-hidden p-2">
            <img src={r.preview} alt={`Previzualizare plasare ${r.brand}`} className="max-h-64 w-full rounded-[20px] object-cover" onError={(e) => ((e.currentTarget.parentElement as HTMLElement).style.display = 'none')} />
            <figcaption className="px-3 py-2 text-xs text-[var(--dim)]">Previzualizare plasare</figcaption>
          </figure>
        )}

        <a href={r.customized} download={`seamly-${r.brand.replace(/\W+/g, '-').toLowerCase()}.mp4`} target="_blank" rel="noopener" className="btn btn-primary w-full">
          <Download size={16} aria-hidden="true" /> Descarcă videoul personalizat
        </a>
        <button type="button" className="btn btn-ghost w-full" onClick={onRestart}>
          <RotateCcw size={16} aria-hidden="true" /> Încă un video
        </button>
      </aside>
    </div>
  );
};
