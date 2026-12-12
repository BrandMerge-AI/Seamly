import React, { useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import { Check, ImagePlus, Sparkles, Users, Wand2 } from 'lucide-react';
import type { SponsorAsset } from '../../lib/api_types';
import type { SponsorVideoClient } from '../../lib/sponsor_client';
import { PIPELINE_LABELS, PLACEMENT_LABELS, type PipelineMode } from '../../lib/gateway';

export interface Brief {
  mode: 'catalog' | 'custom';
  /** '' = let the audience algorithm pick */
  sponsorId: string;
  brandName: string;
  request: string;
  image: File | null;
  audienceOn: boolean;
  venue: string;
  city: string;
  female: number; // 0..100
  interests: string[];
  pipeline: PipelineMode;
}

export const emptyBrief = (request = '', brandName = ''): Brief => ({
  mode: request || brandName ? 'custom' : 'catalog',
  sponsorId: '',
  brandName,
  request,
  image: null,
  audienceOn: false,
  venue: '',
  city: '',
  female: 50,
  interests: [],
  pipeline: 'auto',
});

const INTERESTS: Array<[string, string]> = [
  ['beauty', 'Beauty'], ['fashion', 'Modă'], ['gaming', 'Gaming'], ['esports', 'Esports'], ['tech', 'Tech'],
  ['music', 'Muzică'], ['festival', 'Festival'], ['sport', 'Sport'], ['food', 'Food'], ['travel', 'Călătorii'],
];

const Segmented = <T extends string>({ label, value, options, onChange }: { label: string; value: T; options: Array<[T, string]>; onChange: (v: T) => void }) => (
  <div role="radiogroup" aria-label={label} className="relative inline-flex w-full rounded-full border border-[var(--line)] bg-white/[.03] p-1 sm:w-auto">
    {options.map(([v, l]) => (
      <button
        key={v}
        type="button"
        role="radio"
        aria-checked={value === v}
        onClick={() => onChange(v)}
        className={`relative z-10 flex-1 rounded-full px-4 py-2 text-sm font-semibold transition-colors sm:flex-none ${value === v ? 'text-white' : 'text-[var(--muted)] hover:text-[var(--ink)]'}`}
      >
        {value === v && <motion.span layoutId={`seg-${label}`} className="absolute inset-0 -z-10 rounded-full" style={{ background: 'var(--grad)' }} transition={{ type: 'spring', stiffness: 400, damping: 34 }} />}
        {l}
      </button>
    ))}
  </div>
);

export const BriefStep: React.FC<{
  client: SponsorVideoClient;
  online: boolean;
  brief: Brief;
  onChange: (b: Brief) => void;
  onBack: () => void;
  onStart: () => void;
}> = ({ client, online, brief, onChange, onBack, onStart }) => {
  const [sponsors, setSponsors] = useState<SponsorAsset[] | null>(null);
  const [loadErr, setLoadErr] = useState(false);
  const [imgUrl, setImgUrl] = useState('');
  const set = (p: Partial<Brief>) => onChange({ ...brief, ...p });

  useEffect(() => {
    if (!online) return;
    let live = true;
    setLoadErr(false);
    client.listSponsors().then((s) => live && setSponsors(s), () => live && setLoadErr(true));
    return () => {
      live = false;
    };
  }, [client, online]);

  useEffect(() => {
    if (!brief.image) return setImgUrl('');
    const u = URL.createObjectURL(brief.image);
    setImgUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [brief.image]);

  const valid = brief.mode === 'catalog' || (brief.brandName.trim() && brief.request.trim());

  return (
    <div className="grid gap-6">
      <section className="card p-5 sm:p-7">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <p className="eyebrow">Sponsor</p>
            <h2 className="mt-1 text-2xl font-bold">Ce produs intră în cadru?</h2>
          </div>
          <Segmented label="Sursă sponsor" value={brief.mode} options={[['catalog', 'Din catalog'], ['custom', 'Brand propriu']]} onChange={(mode) => set({ mode })} />
        </div>

        {brief.mode === 'catalog' ? (
          <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3" role="radiogroup" aria-label="Alege sponsorul">
            <SponsorCard selected={brief.sponsorId === ''} onSelect={() => set({ sponsorId: '' })} title="Auto după audiență" sub="Algoritmul alege sponsorul potrivit publicului" badge="Recomandat">
              <div className="grid h-full w-full place-items-center" style={{ background: 'var(--grad)' }}>
                <Wand2 size={34} color="#fff" aria-hidden="true" />
              </div>
            </SponsorCard>
            {!online && <p className="self-center text-sm text-[var(--muted)] sm:col-span-1 lg:col-span-2">Catalogul se încarcă de pe gateway. Gateway-ul e offline, dar poți rula demo-ul sau defini un brand propriu.</p>}
            {online && loadErr && <p className="self-center text-sm text-[#f0506e] lg:col-span-2">Nu am putut încărca sponsorii.</p>}
            {online && !sponsors && !loadErr &&
              [0, 1].map((i) => <div key={i} className="h-[232px] animate-pulse rounded-[22px] border border-[var(--line)] bg-white/[.04]" aria-hidden="true" />)}
            {online &&
              sponsors?.map((s) => (
                <SponsorCard
                  key={s.sponsor_id}
                  selected={brief.sponsorId === s.sponsor_id}
                  onSelect={() => set({ sponsorId: s.sponsor_id })}
                  title={s.brand_name}
                  sub={s.campaign_title}
                  badge={PLACEMENT_LABELS[s.placement_mode] ?? s.placement_mode}
                >
                  <img src={client.sponsorImageUrl(s.sponsor_id)} alt="" loading="lazy" className="h-full w-full object-cover" onError={(e) => (e.currentTarget.style.visibility = 'hidden')} />
                </SponsorCard>
              ))}
          </div>
        ) : (
          <div className="mt-6 grid gap-4 md:grid-cols-[1fr_200px]">
            <div className="grid gap-4">
              <div>
                <label htmlFor="brand-name" className="mb-1.5 block text-sm font-semibold">Nume brand</label>
                <input id="brand-name" className="input" value={brief.brandName} onChange={(e) => set({ brandName: e.target.value })} placeholder="ex. Coca-Cola" />
              </div>
              <div>
                <label htmlFor="brand-req" className="mb-1.5 block text-sm font-semibold">Cererea de plasare</label>
                <textarea id="brand-req" rows={4} className="input resize-y" value={brief.request} onChange={(e) => set({ request: e.target.value })} placeholder="ex. Pune o sticlă de Coca-Cola din sticlă pe pervazul de piatră, cu condens, în dreapta cadrului" />
              </div>
            </div>
            <div>
              <span className="mb-1.5 block text-sm font-semibold" id="img-lbl">Imagine produs <span className="font-normal text-[var(--dim)]">(opțional)</span></span>
              <label className="card flex aspect-square cursor-pointer flex-col items-center justify-center gap-2 overflow-hidden !rounded-2xl border-dashed text-center text-xs text-[var(--muted)] focus-within:outline focus-within:outline-2 focus-within:outline-[var(--green)]">
                {imgUrl ? <img src={imgUrl} alt="Previzualizare produs" className="h-full w-full object-contain p-2" /> : (<><ImagePlus size={22} aria-hidden="true" /> PNG / JPG</>)}
                <input type="file" accept="image/png,image/jpeg,image/webp" className="sr-only" aria-labelledby="img-lbl" onChange={(e) => set({ image: e.target.files?.[0] ?? null })} />
              </label>
              {brief.image && <button type="button" className="mt-2 text-xs text-[var(--muted)] underline" onClick={() => set({ image: null })}>Elimină imaginea</button>}
            </div>
          </div>
        )}
      </section>

      <section className="card p-5 sm:p-7">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="eyebrow" style={{ color: 'var(--green)' }}>Audiență · opțional</p>
            <h2 className="mt-1 text-2xl font-bold">Cine se uită?</h2>
          </div>
          <label className="chip cursor-pointer select-none">
            <input type="checkbox" className="accent-[var(--green)]" checked={brief.audienceOn} onChange={(e) => set({ audienceOn: e.target.checked })} />
            <Users size={14} aria-hidden="true" /> Adaugă context de public
          </label>
        </div>
        {brief.audienceOn && (
          <motion.div initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} className="overflow-hidden">
            <div className="grid gap-4 pt-6 sm:grid-cols-2">
              <div>
                <label htmlFor="venue" className="mb-1.5 block text-sm font-semibold">Eveniment / locație</label>
                <input id="venue" className="input" value={brief.venue} onChange={(e) => set({ venue: e.target.value })} placeholder="ex. Beach, Please! – Main Stage" />
              </div>
              <div>
                <label htmlFor="city" className="mb-1.5 block text-sm font-semibold">Oraș</label>
                <input id="city" className="input" value={brief.city} onChange={(e) => set({ city: e.target.value })} placeholder="ex. Cluj-Napoca" />
              </div>
              <div className="sm:col-span-2">
                <label htmlFor="ratio" className="mb-1.5 flex justify-between text-sm font-semibold">
                  <span>Raport public</span>
                  <span className="font-mono text-xs text-[var(--muted)]">
                    <span style={{ color: 'var(--pink)' }}>F {brief.female}%</span> · <span style={{ color: 'var(--green)' }}>M {100 - brief.female}%</span>
                  </span>
                </label>
                <input
                  id="ratio"
                  type="range"
                  min={0}
                  max={100}
                  step={1}
                  value={brief.female}
                  onChange={(e) => set({ female: +e.target.value })}
                  aria-valuetext={`${brief.female}% femei, ${100 - brief.female}% bărbați`}
                  className="w-full accent-[var(--pink)]"
                />
              </div>
              <fieldset className="sm:col-span-2">
                <legend className="mb-2 text-sm font-semibold">Interese</legend>
                <div className="flex flex-wrap gap-2">
                  {INTERESTS.map(([k, l]) => {
                    const on = brief.interests.includes(k);
                    return (
                      <button
                        key={k}
                        type="button"
                        aria-pressed={on}
                        onClick={() => set({ interests: on ? brief.interests.filter((x) => x !== k) : [...brief.interests, k] })}
                        className={`chip transition-colors ${on ? '!border-[var(--green)] !text-[var(--ink)] !bg-[color-mix(in_srgb,var(--green)_14%,transparent)]' : 'hover:text-[var(--ink)]'}`}
                      >
                        {on && <Check size={12} aria-hidden="true" />} {l}
                      </button>
                    );
                  })}
                </div>
              </fieldset>
            </div>
          </motion.div>
        )}
      </section>

      <section className="card flex flex-col gap-4 p-5 sm:flex-row sm:items-center sm:justify-between sm:p-7">
        <div>
          <p className="eyebrow">Pipeline</p>
          <p className="mt-1 text-sm text-[var(--muted)]">Auto alege singur; 3D generativ pentru obiecte reale, 2D rapid pentru logo-uri plate.</p>
        </div>
        <Segmented label="Mod pipeline" value={brief.pipeline} options={(Object.keys(PIPELINE_LABELS) as PipelineMode[]).map((k) => [k, PIPELINE_LABELS[k]])} onChange={(pipeline) => set({ pipeline })} />
      </section>

      <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-between">
        <button type="button" className="btn btn-ghost" onClick={onBack}>Înapoi</button>
        <div className="flex flex-col items-stretch gap-1 sm:items-end">
          <button type="button" className="btn btn-primary" disabled={!valid} onClick={onStart} style={!valid ? { opacity: 0.45, pointerEvents: 'none' } : undefined}>
            <Sparkles size={16} aria-hidden="true" /> {online ? 'Integrează produsul' : 'Rulează în modul demo'}
          </button>
          {!valid && <p className="text-xs text-[var(--dim)]">Completează numele brandului și cererea.</p>}
          {!online && valid && <p className="text-xs text-[var(--dim)]">Gateway offline: vei vedea un rezultat demo real.</p>}
        </div>
      </div>
    </div>
  );
};

const SponsorCard: React.FC<{ selected: boolean; onSelect: () => void; title: string; sub: string; badge: string; children: React.ReactNode }> = ({ selected, onSelect, title, sub, badge, children }) => (
  <button
    type="button"
    role="radio"
    aria-checked={selected}
    onClick={onSelect}
    className={`group relative overflow-hidden rounded-[22px] border text-left transition-all duration-300 ${selected ? 'border-transparent shadow-[0_0_0_2px_var(--green),0_20px_50px_-20px_var(--green)]' : 'border-[var(--line)] hover:-translate-y-0.5 hover:border-white/20'} bg-white/[.03]`}
  >
    <div className="h-32 overflow-hidden bg-black/40">{children}</div>
    <div className="p-4">
      <span className="chip !py-0.5 !text-[.68rem] font-mono">{badge}</span>
      <p className="mt-2 font-bold leading-tight">{title}</p>
      <p className="mt-1 line-clamp-2 text-xs text-[var(--muted)]">{sub}</p>
    </div>
    {selected && (
      <span className="absolute right-3 top-3 grid h-7 w-7 place-items-center rounded-full bg-[var(--green)] text-black">
        <Check size={15} aria-hidden="true" />
      </span>
    )}
  </button>
);
