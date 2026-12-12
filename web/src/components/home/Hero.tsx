import React, { useRef } from 'react';
import { Link } from 'react-router-dom';
import { motion, useMotionValue, useReducedMotion, useScroll, useSpring, useTransform, type MotionValue } from 'framer-motion';
import { ArrowRight, Check, Play, Shirt } from 'lucide-react';
import { ChainMark } from '../SeamlyLogo';
import { ease } from './Reveal';

const Float: React.FC<{ px: MotionValue<number>; py: MotionValue<number>; d: number; delay: number; bob: string; className: string; children: React.ReactNode }> = ({
  px, py, d, delay, bob, className, children,
}) => {
  const x = useTransform(px, (v) => v * d);
  const y = useTransform(py, (v) => v * d);
  return (
    <motion.div className={`absolute z-10 ${className}`} style={{ x, y }}>
      <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 1, ease, delay }}>
        <div className="bob" style={{ animationDelay: bob }}>{children}</div>
      </motion.div>
    </motion.div>
  );
};

const card = 'glass-hi glass-liquid rounded-[22px] !bg-[rgba(10,10,16,.5)] text-left';

export const Hero: React.FC = () => {
  const ref = useRef<HTMLElement>(null);
  const reduce = useReducedMotion();
  const { scrollYProgress } = useScroll({ target: ref, offset: ['start start', 'end start'] });
  const visualY = useTransform(scrollYProgress, [0, 1], [0, reduce ? 0 : 140]);
  const copyY = useTransform(scrollYProgress, [0, 1], [0, reduce ? 0 : -60]);
  const copyO = useTransform(scrollYProgress, [0, 0.8], [1, reduce ? 1 : 0.2]);

  const rawX = useMotionValue(0);
  const rawY = useMotionValue(0);
  const px = useSpring(rawX, { stiffness: 60, damping: 18 });
  const py = useSpring(rawY, { stiffness: 60, damping: 18 });
  const logoX = useTransform(px, (v) => v * -16);
  const logoY = useTransform(py, (v) => v * -16);

  const onMove = (e: React.PointerEvent) => {
    if (reduce || e.pointerType !== 'mouse') return;
    const r = e.currentTarget.getBoundingClientRect();
    rawX.set((e.clientX - r.left) / r.width - 0.5);
    rawY.set((e.clientY - r.top) / r.height - 0.5);
  };
  const onLeave = () => { rawX.set(0); rawY.set(0); };

  return (
    <section
      ref={ref}
      id="top"
      aria-labelledby="hero-title"
      onPointerMove={onMove}
      onPointerLeave={onLeave}
      className="container-x relative grid min-h-[100svh] items-center gap-10 pt-32 pb-16 sm:pt-36 lg:grid-cols-[1.1fr_.9fr] lg:pb-24"
    >
      <motion.div style={{ y: copyY, opacity: copyO }}>
        <motion.p
          initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.9, ease }}
          className="glass-hi inline-flex items-center gap-2.5 rounded-full py-2 pl-3 pr-4 text-[13px] font-medium text-[#e4e4e7]"
        >
          <span className="ping-dot relative z-[2]" aria-hidden="true" />
          Pentru creatori, branduri &amp; festivaluri
        </motion.p>

        <h1 id="hero-title" className="my-7 text-[clamp(2.75rem,7vw,6.3rem)] font-black leading-[.98] tracking-[-0.045em]">
          {['De la brief la campanie,', 'fără cusături.'].map((t, i) => (
            <span key={t} className="block overflow-hidden pb-[.1em] -mb-[.1em]">
              <motion.span
                className={`inline-block ${i ? 'grad-text' : ''}`}
                initial={{ y: '110%' }} animate={{ y: 0 }} transition={{ duration: 1.1, ease, delay: 0.12 * i }}
              >
                {t}
              </motion.span>
            </span>
          ))}
        </h1>

        <motion.p
          initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 1, ease, delay: 0.3 }}
          className="max-w-[34em] text-[clamp(1.05rem,1.4vw,1.2rem)] leading-relaxed text-[var(--muted)]"
        >
          Seamly conectează brandurile și festivalurile cu creatorii potriviți, apoi integrează produsul sponsorului
          direct în clipul deja filmat, cu AI. Fără editor, fără refilmări: produsul stă fix în scenă, trece în spatele
          oamenilor și preia lumina cadrului.
        </motion.p>

        <motion.div
          initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 1, ease, delay: 0.42 }}
          className="mt-9 flex flex-wrap gap-3"
        >
          <Link to="/studio" className="btn btn-primary btn-shine !h-[52px] !px-7 text-[15px]">
            Încearcă Studio <ArrowRight className="btn-arrow w-4 h-4" aria-hidden="true" />
          </Link>
          <a href="#magie" className="btn btn-ghost glass-hi !h-[52px] !px-7 text-[15px] hover:-translate-y-0.5">
            <Play className="w-4 h-4 text-[var(--green)]" aria-hidden="true" /> Vezi magia
          </a>
        </motion.div>

        <motion.ul
          initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 1, ease, delay: 0.54 }}
          className="mt-8 flex flex-wrap gap-x-6 gap-y-2 text-sm text-[var(--muted)]"
        >
          {['Fără editor video', 'Audit brand safety automat', 'Ocluzie & lumină reale'].map((t) => (
            <li key={t} className="flex items-center gap-2"><Check className="w-4 h-4 text-[var(--green)]" aria-hidden="true" />{t}</li>
          ))}
        </motion.ul>
      </motion.div>

      <motion.div style={{ y: visualY }} className="relative mx-auto aspect-square w-full max-w-[min(560px,88vw)]" aria-hidden="true">
        <div className="halo" />
        <motion.div className="absolute inset-[9%]" style={{ x: logoX, y: logoY }}>
          <ChainMark animated className="logo-breathe h-full w-full" />
        </motion.div>

        <Float px={px} py={py} d={36} delay={1.4} bob="0s" className="left-0 top-[2%] lg:-left-[6%]">
          <div className={`${card} flex items-center gap-3 py-3 pl-3 pr-4`}>
            <span className="grid h-10 w-10 place-items-center rounded-xl text-white" style={{ background: 'var(--grad)' }}><Shirt className="h-5 w-5" aria-hidden="true" /></span>
            <div>
              <small className="block text-xs text-[var(--muted)]">Produs integrat</small>
              <strong className="block text-[15px] leading-snug">Logo Seamly · bluza prezentatorului</strong>
              <small className="block text-xs text-[var(--green)]">Urmărire ✓ · Lumină ✓</small>
            </div>
          </div>
        </Float>

        <Float px={px} py={py} d={-28} delay={1.6} bob="-2.5s" className="right-0 top-[42%] lg:-right-[10%]">
          <div className={`${card} flex min-w-[230px] flex-col gap-2.5 p-4`}>
            <div className="flex items-center justify-between gap-3"><small className="text-xs text-[var(--muted)]">Audit conformitate</small><strong className="font-mono text-sm">100%</strong></div>
            <span className="block h-1.5 overflow-hidden rounded-full bg-white/10"><i className="meter-fill block h-full bg-[image:var(--grad)]" /></span>
            <div className="flex flex-wrap gap-1.5"><span className="tag tag-ok">Brand safety ✓</span><span className="tag tag-ok">#ad ✓</span></div>
          </div>
        </Float>

        <Float px={px} py={py} d={22} delay={1.8} bob="-5s" className="bottom-[2%] left-[4%]">
          <div className={`${card} flex items-center gap-3 py-3 pl-3 pr-5`}>
            <span className="mono-av">BP</span>
            <div>
              <small className="block text-xs text-[var(--muted)]">Brief nou potrivit</small>
              <strong className="block text-[15px] leading-snug">Beach, Please! Festival</strong>
              <small className="block text-xs text-[var(--muted)]">Tech &amp; Music · 96% potrivire</small>
            </div>
          </div>
        </Float>
      </motion.div>
    </section>
  );
};
