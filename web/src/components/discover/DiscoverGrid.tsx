import React, { useEffect, useState } from 'react';
import { AnimatePresence, MotionConfig, motion } from 'framer-motion';
import { SearchX } from 'lucide-react';

/** Brief skeleton on first paint so the grid fades in like real data (mock data loads instantly). */
export const useFakeLoad = (ms = 550) => {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setReady(true), ms);
    return () => clearTimeout(t);
  }, [ms]);
  return ready;
};

interface Props<T> {
  items: T[];
  getKey: (item: T) => string;
  render: (item: T) => React.ReactNode;
  ready: boolean;
  emptyTitle: string;
  emptyText: string;
  onReset: () => void;
  label: string;
}

const Skeleton = () => (
  <div className="card p-5 flex flex-col gap-4 animate-pulse" aria-hidden="true">
    <div className="flex items-center gap-3">
      <div className="h-12 w-12 rounded-2xl bg-white/[.07]" />
      <div className="flex-1 space-y-2"><div className="h-3.5 w-2/3 rounded bg-white/[.07]" /><div className="h-3 w-1/3 rounded bg-white/[.05]" /></div>
    </div>
    <div className="h-3 w-full rounded bg-white/[.05]" />
    <div className="h-3 w-4/5 rounded bg-white/[.05]" />
    <div className="grid grid-cols-3 gap-2"><div className="h-12 rounded-xl bg-white/[.05]" /><div className="h-12 rounded-xl bg-white/[.05]" /><div className="h-12 rounded-xl bg-white/[.05]" /></div>
    <div className="h-11 rounded-full bg-white/[.06]" />
  </div>
);

export function DiscoverGrid<T>({ items, getKey, render, ready, emptyTitle, emptyText, onReset, label }: Props<T>) {
  if (!ready) {
    return (
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3" aria-busy="true" aria-label="Se încarcă">
        {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} />)}
      </div>
    );
  }
  return (
    <MotionConfig reducedMotion="user">
      <AnimatePresence mode="popLayout" initial={false}>
        {items.length === 0 ? (
          <motion.div key="empty" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="card p-10 text-center flex flex-col items-center gap-3">
            <SearchX className="h-10 w-10 text-[var(--dim)]" aria-hidden="true" />
            <h2 className="text-lg font-bold">{emptyTitle}</h2>
            <p className="text-[var(--muted)] max-w-md">{emptyText}</p>
            <button type="button" className="btn btn-ghost mt-2" onClick={onReset}>Resetează filtrele</button>
          </motion.div>
        ) : (
          <motion.ul key="grid" role="list" aria-label={label} className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
            <AnimatePresence mode="popLayout">
              {items.map((item, i) => (
                <motion.li
                  key={getKey(item)}
                  layout
                  initial={{ opacity: 0, scale: 0.96, y: 12 }}
                  animate={{ opacity: 1, scale: 1, y: 0, transition: { duration: 0.4, delay: Math.min(i, 8) * 0.035, ease: [0.22, 1, 0.36, 1] } }}
                  exit={{ opacity: 0, scale: 0.94, transition: { duration: 0.2 } }}
                  transition={{ layout: { type: 'spring', stiffness: 380, damping: 36 } }}
                  className="h-full"
                >
                  {render(item)}
                </motion.li>
              ))}
            </AnimatePresence>
          </motion.ul>
        )}
      </AnimatePresence>
    </MotionConfig>
  );
}

/** Shared card frame: hover lift + gradient edge glow. */
export const LiftCard: React.FC<{ children: React.ReactNode; className?: string }> = ({ children, className = '' }) => (
  <motion.article
    whileHover={{ y: -5 }}
    transition={{ type: 'spring', stiffness: 400, damping: 30 }}
    className={`group card relative h-full p-5 flex flex-col gap-4 overflow-hidden transition-[border-color,box-shadow] duration-300 hover:border-white/20 hover:shadow-[0_24px_60px_-24px_color-mix(in_srgb,var(--pink)_45%,transparent)] focus-within:border-white/20 ${className}`}
  >
    <span aria-hidden="true" className="pointer-events-none absolute -top-24 -right-24 h-48 w-48 rounded-full opacity-0 blur-3xl transition-opacity duration-500 group-hover:opacity-30" style={{ background: 'var(--grad)' }} />
    {children}
  </motion.article>
);

export const Avatar: React.FC<{ initials: string; gradient: string; round?: boolean; size?: string }> = ({ initials, gradient, round, size = 'h-12 w-12 text-base' }) => (
  <span aria-hidden="true" className={`${size} ${round ? 'rounded-full' : 'rounded-2xl'} shrink-0 grid place-items-center font-black text-white shadow-lg`} style={{ background: gradient }}>
    {initials}
  </span>
);

export const Stat: React.FC<{ value: React.ReactNode; label: string; accent?: boolean }> = ({ value, label, accent }) => (
  <div className="rounded-xl border border-[var(--line)] bg-white/[.03] px-2.5 py-2 text-center">
    <div className={`text-[0.95rem] font-bold tabular-nums ${accent ? 'text-[var(--green)]' : ''}`}>{value}</div>
    <div className="text-[0.68rem] uppercase tracking-wide text-[var(--dim)]">{label}</div>
  </div>
);
