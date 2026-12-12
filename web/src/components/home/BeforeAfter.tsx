import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { animate, useInView } from 'framer-motion';
import { ArrowRight, ChevronsLeftRight, Pause, Play, ScanSearch, ShieldCheck, MapPin, Layers } from 'lucide-react';
import { Reveal, SectionHead } from './Reveal';

const steps = [
  { Icon: ScanSearch, t: 'Analiză de scenă', d: 'Un model de viziune parcurge clipul cadru cu cadru.' },
  { Icon: ShieldCheck, t: 'Brand safety', d: 'Contextul e verificat înainte de orice plasare.' },
  { Icon: MapPin, t: 'Locul potrivit', d: 'Pervazul de piatră: stabil, vizibil, natural.' },
  { Icon: Layers, t: 'Compoziție & QA', d: 'Ocluzie, lumină și blur de mișcare, apoi control automat.' },
];

const prefersReduced = () => typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

export const BeforeAfter: React.FC = () => {
  const frame = useRef<HTMLDivElement>(null);
  const before = useRef<HTMLVideoElement>(null);
  const after = useRef<HTMLVideoElement>(null);
  const dragging = useRef(false);
  const touched = useRef(false);
  const [pos, setPos] = useState(50);
  const [playing, setPlaying] = useState(() => !prefersReduced());
  const near = useInView(frame, { once: true, margin: '300px' }); // attach sources only when close
  const visible = useInView(frame, { amount: 0.3 });

  // Play only while visible (and not paused by the user)
  useEffect(() => {
    if (!near) return;
    for (const v of [before.current, after.current]) {
      if (!v) continue;
      if (visible && playing) v.play().catch(() => {});
      else v.pause();
    }
  }, [near, visible, playing]);

  // One-time nudge so people see it's draggable
  useEffect(() => {
    if (!visible || touched.current || prefersReduced()) return;
    touched.current = true;
    const c = animate(50, [50, 68, 34, 50], { duration: 2.4, ease: 'easeInOut', delay: 0.6, onUpdate: (v) => { if (!dragging.current) setPos(v); } });
    return () => c.stop();
  }, [visible]);

  const sync = () => {
    const a = after.current, b = before.current;
    if (a && b && Math.abs(a.currentTime - b.currentTime) > 0.12) b.currentTime = a.currentTime;
  };

  const fromPointer = (clientX: number) => {
    const r = frame.current!.getBoundingClientRect();
    setPos(Math.min(100, Math.max(0, ((clientX - r.left) / r.width) * 100)));
  };

  const onKey = (e: React.KeyboardEvent) => {
    const step = { ArrowLeft: -2, ArrowDown: -2, ArrowRight: 2, ArrowUp: 2, PageDown: -10, PageUp: 10 }[e.key];
    if (step !== undefined) setPos((p) => Math.min(100, Math.max(0, p + step)));
    else if (e.key === 'Home') setPos(0);
    else if (e.key === 'End') setPos(100);
    else return;
    touched.current = true;
    e.preventDefault();
  };

  const vid = 'absolute inset-0 h-full w-full object-cover';

  return (
    <section id="magie" aria-labelledby="magie-title" className="container-x scroll-mt-28 py-24 sm:py-32">
      <div className="grid items-center gap-12 lg:grid-cols-[1fr_auto] lg:gap-20">
        <div>
          <SectionHead id="magie-title" kicker="Vezi magia" title={<>Același clip. <span className="grad-text">Un sponsor în plus.</span></>}>
            Clipul a fost filmat fără niciun produs în cadru. Seamly a găsit pervazul de piatră și a așezat acolo o sticlă
            de Coca-Cola, cu AI. Trage de separator ca să compari.
          </SectionHead>
          <ol className="grid gap-3 sm:grid-cols-2">
            {steps.map(({ Icon, t, d }, i) => (
              <Reveal as="li" key={t} delay={i * 0.07} className="card spot flex gap-3 !rounded-[20px] p-4">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-[var(--line)] bg-white/5 text-[var(--pink)]"><Icon className="h-5 w-5" aria-hidden="true" /></span>
                <span><strong className="block text-[15px]">{t}</strong><span className="text-sm text-[var(--muted)]">{d}</span></span>
              </Reveal>
            ))}
          </ol>
          <Reveal delay={0.2} className="mt-8">
            <Link to="/studio" className="btn btn-primary btn-shine">Încearcă pe clipul tău <ArrowRight className="btn-arrow h-4 w-4" aria-hidden="true" /></Link>
          </Reveal>
        </div>

        <Reveal className="mx-auto w-full max-w-[380px]">
          <figure>
            <div className="relative rounded-[32px] p-2 glass-hi">
              <div
                ref={frame}
                className="relative aspect-[9/16] max-h-[78svh] w-full cursor-ew-resize select-none overflow-hidden rounded-[26px] bg-[var(--bg-2)] [touch-action:pan-y]"
                onPointerDown={(e) => { dragging.current = touched.current = true; e.currentTarget.setPointerCapture(e.pointerId); fromPointer(e.clientX); }}
                onPointerMove={(e) => dragging.current && fromPointer(e.clientX)}
                onPointerUp={() => { dragging.current = false; }}
                onPointerCancel={() => { dragging.current = false; }}
              >
                <video
                  ref={after}
                  className={vid}
                  src={near ? '/demo/customized.mp4' : undefined}
                  poster="/demo/poster.jpg"
                  muted loop playsInline preload="metadata"
                  aria-label="Clipul după: sticla de Coca-Cola integrată de AI pe pervazul de piatră"
                  onTimeUpdate={sync}
                  onSeeked={sync}
                />
                <video
                  ref={before}
                  className={vid}
                  style={{ clipPath: `inset(0 ${100 - pos}% 0 0)` }}
                  src={near ? '/demo/original.mp4' : undefined}
                  poster="/demo/poster.jpg"
                  muted loop playsInline preload="metadata"
                  aria-label="Clipul original, fără produs"
                />

                <span className="pointer-events-none absolute left-3 top-3 rounded-full bg-black/55 px-3 py-1 text-xs font-semibold backdrop-blur" style={{ opacity: pos < 12 ? 0 : 1 }}>Înainte</span>
                <span className="pointer-events-none absolute right-3 top-3 rounded-full bg-[var(--pink)]/85 px-3 py-1 text-xs font-semibold backdrop-blur" style={{ opacity: pos > 88 ? 0 : 1 }}>După · AI</span>

                <div className="pointer-events-none absolute inset-y-0 w-0.5 -translate-x-1/2 bg-white shadow-[0_0_18px_rgba(255,255,255,.6)]" style={{ left: `${pos}%` }} />
                <div
                  role="slider"
                  tabIndex={0}
                  aria-label="Separator înainte / după"
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={Math.round(pos)}
                  aria-valuetext={`${Math.round(pos)}% clip original vizibil`}
                  onKeyDown={onKey}
                  className="absolute top-1/2 grid h-12 w-12 -translate-x-1/2 -translate-y-1/2 place-items-center rounded-full border border-white/40 bg-white/15 text-white shadow-[0_8px_30px_rgba(0,0,0,.5)] backdrop-blur-md transition-transform hover:scale-110"
                  style={{ left: `${pos}%` }}
                >
                  <ChevronsLeftRight className="h-5 w-5" aria-hidden="true" />
                </div>

                <button
                  type="button"
                  onPointerDown={(e) => e.stopPropagation()}
                  onClick={() => setPlaying((p) => !p)}
                  aria-label={playing ? 'Pune pe pauză clipurile' : 'Pornește clipurile'}
                  className="absolute bottom-3 right-3 grid h-11 w-11 place-items-center rounded-full bg-black/55 text-white backdrop-blur hover:bg-black/70"
                >
                  {playing ? <Pause className="h-4 w-4" aria-hidden="true" /> : <Play className="h-4 w-4" aria-hidden="true" />}
                </button>
              </div>
            </div>
            <figcaption className="mt-4 px-2 text-center text-sm leading-relaxed text-[var(--muted)]">
              Sticla de Coca-Cola a fost așezată de AI pe pervazul de piatră: rămâne fixă când camera se mișcă și trece
              în spatele oamenilor care trec prin fața ei. Niciun editor implicat.
            </figcaption>
          </figure>
        </Reveal>
      </div>
    </section>
  );
};
