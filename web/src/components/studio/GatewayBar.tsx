import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { Play, RotateCcw, Settings2 } from 'lucide-react';
import { SponsorVideoClient } from '../../lib/sponsor_client';
import type { HealthResponse } from '../../lib/api_types';
import { DEFAULT_GATEWAY_URL, loadGatewayUrl, saveGatewayUrl } from '../../lib/gateway';

export type Online = 'checking' | 'online' | 'offline';

export function useGateway() {
  const [url, setUrlState] = useState(loadGatewayUrl);
  const client = useMemo(() => new SponsorVideoClient(url), [url]);
  const [online, setOnline] = useState<Online>('checking');
  const [health, setHealth] = useState<HealthResponse | null>(null);

  const check = useCallback(async () => {
    try {
      const h = await client.checkHealth();
      setHealth(h);
      setOnline('online');
    } catch {
      setHealth(null);
      setOnline('offline');
    }
  }, [client]);

  useEffect(() => {
    setOnline('checking');
    check();
    const t = window.setInterval(check, 10000);
    return () => window.clearInterval(t);
  }, [check]);

  const setUrl = (u: string) => {
    const clean = u.trim().replace(/\/+$/, '') || DEFAULT_GATEWAY_URL;
    saveGatewayUrl(clean);
    setUrlState(clean);
  };

  return { url, setUrl, client, online, health, recheck: check };
}

type Props = ReturnType<typeof useGateway> & { onDemo: () => void; demoDisabled?: boolean };

export const GatewayBar: React.FC<Props> = ({ url, setUrl, online, health, recheck, onDemo, demoDisabled }) => {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(url);
  const wrap = useRef<HTMLDivElement>(null);

  useEffect(() => setDraft(url), [url]);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => !wrap.current?.contains(e.target as Node) && setOpen(false);
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const heavyOff = online === 'online' && health?.heavy_16gb_node?.status !== 'ok' && health?.heavy_16gb_node?.status !== 'online';
  const color = online === 'online' ? (heavyOff ? '#f5b544' : 'var(--green)') : online === 'offline' ? '#f0506e' : 'var(--dim)';
  const text =
    online === 'checking' ? 'Verific gateway…' : online === 'offline' ? 'Gateway offline' : heavyOff ? 'Gateway online · nod GPU offline' : 'Gateway online';

  return (
    <div className="flex flex-wrap items-center gap-2" ref={wrap}>
      <span className="chip" role="status" aria-live="polite" title={url}>
        <span className="relative flex h-2 w-2">
          {online === 'online' && <span className="absolute inline-flex h-full w-full animate-ping rounded-full opacity-60" style={{ background: color }} />}
          <span className="relative inline-flex h-2 w-2 rounded-full" style={{ background: color }} />
        </span>
        {text}
      </span>
      <div className="relative">
        <button type="button" className="chip hover:text-[var(--ink)]" aria-expanded={open} aria-haspopup="dialog" onClick={() => setOpen((o) => !o)}>
          <Settings2 size={14} aria-hidden="true" /> Setări
        </button>
        <AnimatePresence>
          {open && (
            <motion.form
              role="dialog"
              aria-label="Setări gateway"
              initial={{ opacity: 0, y: -6, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -6, scale: 0.98 }}
              transition={{ duration: 0.2 }}
              className="glass absolute right-0 z-30 mt-2 w-[min(320px,calc(100vw-2rem))] rounded-2xl p-4 shadow-2xl"
              onSubmit={(e) => {
                e.preventDefault();
                setUrl(draft);
                setOpen(false);
              }}
            >
              <label htmlFor="gw-url" className="eyebrow block mb-2">URL gateway</label>
              <input id="gw-url" className="input font-mono text-sm" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder={DEFAULT_GATEWAY_URL} autoFocus inputMode="url" spellCheck={false} />
              <p className="mt-2 text-xs text-[var(--dim)]">Se salvează în acest browser. Implicit: <span className="font-mono">{DEFAULT_GATEWAY_URL}</span></p>
              <div className="mt-3 flex gap-2">
                <button type="submit" className="btn btn-primary !min-h-9 !py-2 text-xs flex-1">Salvează</button>
                <button type="button" className="btn btn-ghost !min-h-9 !py-2 text-xs" onClick={() => recheck()} aria-label="Verifică din nou conexiunea">
                  <RotateCcw size={14} aria-hidden="true" />
                </button>
              </div>
            </motion.form>
          )}
        </AnimatePresence>
      </div>
      <button type="button" className="chip hover:text-[var(--ink)] disabled:opacity-40" onClick={onDemo} disabled={demoDisabled}>
        <Play size={13} aria-hidden="true" /> Vezi demo
      </button>
    </div>
  );
};
