import React, { useEffect, useId, useState } from 'react';
import { CheckCircle2, Download, Film, ImagePlus, Info, Loader2, Save, Sparkles, Trash2, TriangleAlert, Upload, X } from 'lucide-react';
import { PLACEMENTS } from '../../data/discover';
import { chatApi, chatUpload, mediaUrl, type Conversation } from '../../lib/chatApi';

/** Studio brief inside a conversation: the sponsor's requirements + product photos, the creator's source video.
 *  Visible to the platform on purpose (the AI placement step will read it), unlike the encrypted chat. */
export const StudioBrief: React.FC<{ conv: Conversation; onChange: (c: Conversation) => void; onClose: () => void }> = ({ conv, onChange, onClose }) => {
  const sponsor = conv.my_role === 'brand';
  const b = conv.brief;
  const [form, setForm] = useState({ product: b.product ?? '', placement: b.placement ?? '', requirements: b.requirements ?? '' });
  const [busy, setBusy] = useState<string | null>(null);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState('');
  const ids = { product: useId(), placement: useId(), req: useId(), photos: useId(), video: useId() };

  const gen = b.generation;
  const running = gen?.status === 'running';
  useEffect(() => { // while the placement renders: poll its progress; the finished video lands in the brief
    if (!running) return;
    const t = setInterval(() => chatApi<Conversation>(`/conversations/${conv.id}/generation`).then(onChange, () => {}), 4000);
    return () => clearInterval(t);
  }, [running, conv.id, onChange]);

  useEffect(() => { // another tab / the other side changed it
    setForm({ product: conv.brief.product ?? '', placement: conv.brief.placement ?? '', requirements: conv.brief.requirements ?? '' });
  }, [conv.id, conv.brief.product, conv.brief.placement, conv.brief.requirements]);

  const run = async (what: string, job: () => Promise<Conversation>) => {
    setBusy(what); setError(''); setProgress(0);
    try { onChange(await job()); } catch (e) { setError((e as Error).message); } finally { setBusy(null); }
  };
  const dirty = form.product !== (b.product ?? '') || form.placement !== (b.placement ?? '') || form.requirements !== (b.requirements ?? '');
  const upload = (path: string, field: string, files: FileList | null) => {
    if (!files?.length) return;
    const fd = new FormData();
    Array.from(files).forEach(f => fd.append(field, f));
    run(field, () => chatUpload<Conversation>(`/conversations/${conv.id}/${path}`, fd, setProgress));
  };

  return (
    <aside className="card !bg-[#0d0d14] w-full max-w-md xl:max-w-none p-5 flex flex-col gap-5 overflow-y-auto" aria-label="Brief Studio">
      <header className="flex items-start justify-between gap-3">
        <div>
          <p className="eyebrow">Studio</p>
          <h2 className="text-lg font-bold">Brief pentru plasare</h2>
        </div>
        <button type="button" onClick={onClose} className="btn btn-ghost !min-h-[40px] !px-3" aria-label="Închide brief-ul"><X className="h-4 w-4" aria-hidden="true" /></button>
      </header>

      <p className="text-xs text-[var(--muted)] flex gap-2 rounded-xl border border-[var(--line)] p-3">
        <Info className="h-4 w-4 shrink-0" aria-hidden="true" />
        Mesajele din chat sunt criptate end-to-end. Brief-ul și fișierele lui nu sunt: platforma le folosește pentru generarea plasării.
      </p>

      <section className="flex flex-col gap-3">
        <h3 className="text-sm font-semibold">Cerințele sponsorului</h3>
        {sponsor ? (
          <>
            <label htmlFor={ids.product} className="text-xs text-[var(--dim)]">Produs</label>
            <input id={ids.product} className="input" maxLength={200} placeholder="ex. Coca-Cola 0,5 L" value={form.product} onChange={e => setForm({ ...form, product: e.target.value })} />
            <label htmlFor={ids.placement} className="text-xs text-[var(--dim)]">Tip de plasare</label>
            <select id={ids.placement} className="input cursor-pointer" value={form.placement} onChange={e => setForm({ ...form, placement: e.target.value })}>
              <option value="" className="bg-[#0d0d14]">Alege…</option>
              {PLACEMENTS.map(p => <option key={p} value={p} className="bg-[#0d0d14]">{p}</option>)}
            </select>
            <label htmlFor={ids.req} className="text-xs text-[var(--dim)]">Ce trebuie să apară și ce nu</label>
            <textarea id={ids.req} className="input min-h-[110px]" maxLength={4000} placeholder="ex. Sticla ținută în mână în primele 10 secunde, eticheta spre cameră, fără alcool în cadru." value={form.requirements} onChange={e => setForm({ ...form, requirements: e.target.value })} />
            <button type="button" className="btn btn-primary self-start" disabled={!dirty || busy !== null} onClick={() => run('save', () => chatApi(`/conversations/${conv.id}/brief`, { method: 'PUT', body: JSON.stringify(form) }))}>
              {busy === 'save' ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Save className="h-4 w-4" aria-hidden="true" />} Salvează brief-ul
            </button>
          </>
        ) : b.requirements || b.product || b.placement ? (
          <dl className="text-sm flex flex-col gap-2">
            {b.product && <div><dt className="text-xs text-[var(--dim)]">Produs</dt><dd>{b.product}</dd></div>}
            {b.placement && <div><dt className="text-xs text-[var(--dim)]">Tip de plasare</dt><dd>{b.placement}</dd></div>}
            {b.requirements && <div><dt className="text-xs text-[var(--dim)]">Cerințe</dt><dd className="whitespace-pre-wrap">{b.requirements}</dd></div>}
          </dl>
        ) : <p className="text-sm text-[var(--muted)]">Sponsorul nu a completat încă brief-ul.</p>}
      </section>

      <section className="flex flex-col gap-3">
        <h3 className="text-sm font-semibold">Poze cu produsul ({b.assets?.length ?? 0})</h3>
        {b.assets?.length ? (
          <ul className="grid grid-cols-3 gap-2">
            {b.assets.map(a => (
              <li key={a.url} className="relative group">
                <a href={mediaUrl(a.url)} target="_blank" rel="noopener noreferrer" aria-label={`Deschide ${a.name}`}>
                  <img src={mediaUrl(a.url)} alt={a.name} className="aspect-square w-full rounded-xl object-cover border border-[var(--line)]" />
                </a>
                {sponsor && (
                  <button type="button" disabled={busy !== null} aria-label={`Șterge ${a.name}`}
                    onClick={() => run('del', () => chatApi(`/conversations/${conv.id}/assets?url=${encodeURIComponent(a.url)}`, { method: 'DELETE' }))}
                    className="absolute top-1 right-1 grid place-items-center h-8 w-8 rounded-full bg-black/70 text-white">
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                )}
              </li>
            ))}
          </ul>
        ) : <p className="text-sm text-[var(--muted)]">{sponsor ? 'Adaugă poze cu produsul sau logo-ul, din mai multe unghiuri.' : 'Încă nicio poză.'}</p>}
        {sponsor && (
          <label htmlFor={ids.photos} className={`btn btn-ghost self-start cursor-pointer ${busy ? 'pointer-events-none opacity-50' : ''}`}>
            {busy === 'files' ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <ImagePlus className="h-4 w-4" aria-hidden="true" />} Adaugă poze
            <input id={ids.photos} type="file" accept="image/jpeg,image/png,image/webp" multiple className="sr-only" onChange={e => { upload('assets', 'files', e.target.files); e.target.value = ''; }} />
          </label>
        )}
      </section>

      <section className="flex flex-col gap-3">
        <h3 className="text-sm font-semibold">Clipul creatorului</h3>
        {b.video ? (
          <figure className="flex flex-col gap-1">
            <video src={mediaUrl(b.video.url)} controls preload="metadata" className="w-full rounded-xl border border-[var(--line)] bg-black max-h-[320px]" />
            <figcaption className="text-xs text-[var(--dim)] truncate">{b.video.name}</figcaption>
          </figure>
        ) : <p className="text-sm text-[var(--muted)]">{sponsor ? 'Creatorul încă nu a încărcat clipul.' : 'Încarcă clipul deja filmat (MP4, MOV sau WebM).'}</p>}
        {!sponsor && (
          <label htmlFor={ids.video} className={`btn btn-primary self-start cursor-pointer ${busy ? 'pointer-events-none opacity-50' : ''}`}>
            {busy === 'file' ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : b.video ? <Film className="h-4 w-4" aria-hidden="true" /> : <Upload className="h-4 w-4" aria-hidden="true" />}
            {busy === 'file' ? `Se încarcă… ${Math.round(progress * 100)}%` : b.video ? 'Înlocuiește clipul' : 'Încarcă clipul'}
            <input id={ids.video} type="file" accept="video/mp4,video/quicktime,video/webm" className="sr-only" onChange={e => { upload('video', 'file', e.target.files); e.target.value = ''; }} />
          </label>
        )}
      </section>

      <section className="flex flex-col gap-3">
        <h3 className="text-sm font-semibold">Plasarea generată</h3>
        {running && gen && (
          <div className="flex flex-col gap-2" role="status">
            <div className="h-2 rounded-full bg-white/[.08] overflow-hidden">
              <div className="h-full bg-[var(--pink)] transition-[width] duration-700" style={{ width: `${Math.max(4, gen.percent)}%` }} />
            </div>
            <p className="text-xs text-[var(--muted)] flex gap-2"><Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" aria-hidden="true" />{gen.percent}% · {gen.message}</p>
          </div>
        )}
        {gen?.status === 'failed' && <p className="text-sm text-[#ff6b8b] flex gap-2"><TriangleAlert className="h-4 w-4 shrink-0" aria-hidden="true" />{gen.error}</p>}
        {b.result && (
          <figure className="flex flex-col gap-2">
            <video src={mediaUrl(b.result.url)} controls preload="metadata" className="w-full rounded-xl border border-[var(--line)] bg-black max-h-[360px]" />
            <figcaption className={`text-xs flex gap-2 ${b.result.qa_passed ? 'text-[var(--green)]' : 'text-[var(--muted)]'}`}>
              {b.result.qa_passed ? <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" /> : <TriangleAlert className="h-4 w-4 shrink-0" aria-hidden="true" />}
              <span>{b.result.qa_passed ? 'Verificarea automată a trecut.' : 'De verificat de un om înainte de publicare.'} {b.result.qa_notes.replace(/^\[[^\]]*\]\s*/, '')}</span>
            </figcaption>
            <a href={mediaUrl(b.result.url)} download="seamly-plasare.mp4" className="btn btn-ghost self-start"><Download className="h-4 w-4" aria-hidden="true" /> Descarcă</a>
          </figure>
        )}
        {!running && !b.result && !gen && <p className="text-sm text-[var(--muted)]">{sponsor ? 'Când ai clipul creatorului și cel puțin o poză, generează plasarea.' : 'Sponsorul pornește generarea după ce încarci clipul.'}</p>}
      </section>

      {error && <p role="alert" className="text-sm text-[#ff6b8b]">{error}</p>}

      {sponsor && (
        <>
          <button type="button" className="btn btn-primary" disabled={running || busy !== null || !b.video || !b.assets?.length || dirty}
            title={!b.video || !b.assets?.length ? 'Are nevoie de clipul creatorului și de cel puțin o poză' : dirty ? 'Salvează întâi brief-ul' : undefined}
            onClick={() => run('gen', () => chatApi(`/conversations/${conv.id}/generate`, { method: 'POST' }))}>
            {running || busy === 'gen' ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Sparkles className="h-4 w-4" aria-hidden="true" />}
            {running ? 'Se generează…' : b.result ? 'Generează din nou' : 'Generează plasarea'}
          </button>
          <p className="text-xs text-[var(--dim)] -mt-3">Durează câteva minute. Primele 30 s din clip, cu Nano Banana 3 și Omni prin API-ul Gemini.</p>
        </>
      )}
    </aside>
  );
};
