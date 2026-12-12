import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { motion, AnimatePresence, useReducedMotion } from 'framer-motion';
import { X, Upload, Trash2, Plus, FileText, Link2 } from 'lucide-react';
import { MaterialCategory, MaterialsDrawerState } from '../../types/agent';
import { agentStrings } from '../../i18n/ro/agent';
import { attachFileToStorage } from '../../services/uploadService';
import { fileBlobStorage } from '../../services/persistenceService';
import { validateFileUpload, validateInterval } from '../../utils/agentValidation';
import { isSafeHttpUrl } from '../../utils/sanitize';

interface Props {
  isOpen: boolean;
  materials: MaterialsDrawerState;
  userId: string;
  conversationId: string;
  triggerRef: React.RefObject<HTMLElement | null>;
  onTabChange: (tab: MaterialCategory) => void;
  onChange: (updater: (prev: MaterialsDrawerState) => MaterialsDrawerState) => void;
  onClose: () => void;
}

const TABS: Array<{ key: MaterialCategory; label: string }> = [
  { key: 'items', label: agentStrings.tabItems },
  { key: 'files', label: agentStrings.tabFiles },
  { key: 'look', label: agentStrings.tabLook },
  { key: 'schedule', label: agentStrings.tabSchedule },
];

const uid = (p: string) => `${p}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;

const Row: React.FC<{ title: string; sub?: string; onRemove: () => void; removeLabel: string }> = ({
  title,
  sub,
  onRemove,
  removeLabel,
}) => (
  <li className="flex items-center gap-3 rounded-2xl border border-[var(--line)] bg-white/[0.03] px-3.5 py-2.5">
    <div className="min-w-0 flex-1">
      <p className="truncate text-sm font-medium">{title}</p>
      {sub && <p className="truncate text-xs text-[var(--dim)]">{sub}</p>}
    </div>
    <button
      type="button"
      onClick={onRemove}
      aria-label={removeLabel}
      className="grid h-10 w-10 shrink-0 place-items-center rounded-xl text-[var(--dim)] hover:bg-white/5 hover:text-[var(--pink)]"
    >
      <Trash2 className="h-4 w-4" aria-hidden="true" />
    </button>
  </li>
);

export const MaterialsDrawer: React.FC<Props> = ({
  isOpen,
  materials,
  userId,
  conversationId,
  triggerRef,
  onTabChange,
  onChange,
  onClose,
}) => {
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const reduce = useReducedMotion();
  const [error, setError] = useState<string | null>(null);
  const [itemName, setItemName] = useState('');
  const [itemNotes, setItemNotes] = useState('');
  const [refInput, setRefInput] = useState('');
  const [start, setStart] = useState('00:00');
  const [end, setEnd] = useState('00:05');
  const [markerNote, setMarkerNote] = useState('');

  const tab = materials.activeTab;

  // Esc, focus trap, return focus to the trigger on close.
  useEffect(() => {
    if (!isOpen) return;
    const trigger = triggerRef.current;
    dialogRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key !== 'Tab' || !dialogRef.current) return;
      const f = dialogRef.current.querySelectorAll<HTMLElement>(
        'button:not([disabled]), [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'
      );
      if (!f.length) return;
      const first = f[0];
      const last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('keydown', onKey);
      trigger?.focus();
    };
  }, [isOpen, onClose, triggerRef]);

  useEffect(() => setError(null), [tab]);

  const handleFiles = async (list: FileList | null) => {
    if (!list) return;
    setError(null);
    for (const file of Array.from(list)) {
      const check = validateFileUpload(file, materials.files);
      if (!check.valid) {
        setError(check.error ?? agentStrings.errors.validation);
        continue;
      }
      const { meta } = await attachFileToStorage({
        file,
        userId,
        conversationId,
        category: 'files',
        order: materials.files.length,
      });
      if (meta.status === 'error') setError('Fișierul nu a putut fi salvat local.');
      onChange((prev) => ({ ...prev, files: [...prev.files, meta] }));
    }
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const addItem = (e: React.FormEvent) => {
    e.preventDefault();
    if (!itemName.trim()) return;
    const item = { id: uid('itm'), name: itemName.trim(), notes: itemNotes.trim() || undefined };
    onChange((prev) => ({ ...prev, physicalItems: [...prev.physicalItems, item] }));
    setItemName('');
    setItemNotes('');
  };

  const addReference = (e: React.FormEvent) => {
    e.preventDefault();
    const url = refInput.trim();
    if (!isSafeHttpUrl(url)) {
      setError('Adaugă un link valid (http/https).');
      return;
    }
    setError(null);
    onChange((prev) => ({
      ...prev,
      lookPreferences: { ...prev.lookPreferences, references: [...prev.lookPreferences.references, url] },
    }));
    setRefInput('');
  };

  const addMarker = (e: React.FormEvent) => {
    e.preventDefault();
    const err = validateInterval(start, end);
    if (err) {
      setError(err);
      return;
    }
    setError(null);
    const slot = { id: uid('tm'), label: `${start}–${end}`, notes: markerNote.trim() || undefined };
    onChange((prev) => ({ ...prev, timeMarkers: [...prev.timeMarkers, slot] }));
    setMarkerNote('');
  };

  const label = 'mb-1.5 block text-xs font-medium text-[var(--muted)]';

  // portal: PageShell's <main> is a z-10 stacking context, which would put overlays under the floating navbar
  return createPortal(
    <AnimatePresence>
      {isOpen && (
        <div className="fixed inset-0 z-[60] flex justify-end">
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={onClose}
            aria-hidden="true"
            className="absolute inset-0 bg-black/55 backdrop-blur-[3px]"
          />
          <motion.div
            ref={dialogRef}
            tabIndex={-1}
            role="dialog"
            aria-modal="true"
            aria-labelledby="materials-title"
            initial={reduce ? { opacity: 0 } : { x: '100%' }}
            animate={reduce ? { opacity: 1 } : { x: 0 }}
            exit={reduce ? { opacity: 0 } : { x: '100%' }}
            transition={{ duration: reduce ? 0.1 : 0.45, ease: [0.22, 1, 0.36, 1] }}
            className="glass relative m-0 flex h-full w-full max-w-[440px] flex-col overflow-hidden bg-[var(--bg-2)]/80 outline-none sm:m-3 sm:h-[calc(100%-1.5rem)] sm:rounded-[var(--radius)]"
          >
            <div className="flex items-start justify-between gap-3 border-b border-[var(--line)] p-5">
              <div>
                <p className="eyebrow">Context brief</p>
                <h2 id="materials-title" className="mt-1 text-lg font-bold">
                  {agentStrings.drawerTitle}
                </h2>
                <p className="mt-1 text-xs text-[var(--dim)]">{agentStrings.drawerSubtitle}</p>
              </div>
              <button
                type="button"
                onClick={onClose}
                aria-label="Închide panoul de materiale"
                className="grid h-11 w-11 shrink-0 place-items-center rounded-full text-[var(--muted)] hover:bg-white/5 hover:text-white"
              >
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>

            <div role="tablist" aria-label="Categorii materiale" className="flex gap-1.5 overflow-x-auto px-5 pt-4">
              {TABS.map((t) => {
                const active = t.key === tab;
                return (
                  <button
                    key={t.key}
                    type="button"
                    role="tab"
                    id={`mat-tab-${t.key}`}
                    aria-selected={active}
                    aria-controls="mat-panel"
                    onClick={() => onTabChange(t.key)}
                    className={`relative min-h-[40px] shrink-0 rounded-full px-4 text-sm font-semibold transition-colors ${
                      active ? 'text-white' : 'text-[var(--muted)] hover:text-white'
                    }`}
                  >
                    {active && (
                      <motion.span
                        layoutId="mat-tab-pill"
                        className="absolute inset-0 -z-10 rounded-full border border-[var(--line)] bg-white/[0.08]"
                        transition={{ duration: reduce ? 0 : 0.35, ease: [0.22, 1, 0.36, 1] }}
                      />
                    )}
                    {t.label}
                  </button>
                );
              })}
            </div>

            <div
              id="mat-panel"
              role="tabpanel"
              aria-labelledby={`mat-tab-${tab}`}
              className="flex-1 space-y-4 overflow-y-auto p-5"
            >
              {error && (
                <p role="alert" className="rounded-2xl border border-[var(--pink)]/40 bg-[var(--pink)]/10 px-3.5 py-2.5 text-xs">
                  {error}
                </p>
              )}

              {tab === 'items' && (
                <>
                  <p className="text-sm text-[var(--muted)]">
                    Produsul pe care Seamly îl inserează în video și unde ar trebui să stea.
                  </p>
                  <form onSubmit={addItem} className="space-y-3">
                    <div>
                      <label htmlFor="mat-item-name" className={label}>Produs</label>
                      <input id="mat-item-name" className="input" value={itemName} onChange={(e) => setItemName(e.target.value)} placeholder="ex. Sticlă Coca-Cola 330 ml" />
                    </div>
                    <div>
                      <label htmlFor="mat-item-notes" className={label}>Suprafață preferată (opțional)</label>
                      <input id="mat-item-notes" className="input" value={itemNotes} onChange={(e) => setItemNotes(e.target.value)} placeholder="ex. pe pervazul din spatele creatorului" />
                    </div>
                    <button type="submit" disabled={!itemName.trim()} className="btn btn-ghost w-full disabled:opacity-40">
                      <Plus className="h-4 w-4" aria-hidden="true" /> Adaugă produs
                    </button>
                  </form>
                  <ul className="space-y-2">
                    {materials.physicalItems.map((it) => (
                      <Row
                        key={it.id}
                        title={it.name}
                        sub={it.notes}
                        removeLabel={`Elimină produsul ${it.name}`}
                        onRemove={() => onChange((prev) => ({ ...prev, physicalItems: prev.physicalItems.filter((x) => x.id !== it.id) }))}
                      />
                    ))}
                  </ul>
                </>
              )}

              {tab === 'files' && (
                <>
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    className="flex w-full flex-col items-center gap-2 rounded-[22px] border border-dashed border-white/15 bg-white/[0.02] px-4 py-8 text-center transition-colors hover:border-[var(--green)]/50 hover:bg-white/[0.04]"
                  >
                    <Upload className="h-6 w-6 text-[var(--green)]" aria-hidden="true" />
                    <span className="text-sm font-semibold">Încarcă fotografii ale produsului, logo sau clipul</span>
                    <span className="text-xs text-[var(--dim)]">PNG, JPG, WEBP, SVG, PDF, MP4, MOV · max. 50 MB</span>
                  </button>
                  <input
                    ref={fileInputRef}
                    type="file"
                    multiple
                    className="sr-only"
                    aria-label="Alege fișiere"
                    accept="image/png,image/jpeg,image/webp,image/svg+xml,application/pdf,video/mp4,video/quicktime"
                    onChange={(e) => void handleFiles(e.target.files)}
                  />
                  <ul className="space-y-2">
                    {materials.files.map((f) => (
                      <Row
                        key={f.id}
                        title={f.name}
                        sub={`${(f.size / 1024 / 1024).toFixed(1)} MB${f.status === 'ready' ? '' : ' · nesalvat local'}`}
                        removeLabel={`Elimină fișierul ${f.name}`}
                        onRemove={() => {
                          void fileBlobStorage.deleteBlob(f.attachmentId, userId);
                          onChange((prev) => ({ ...prev, files: prev.files.filter((x) => x.id !== f.id) }));
                        }}
                      />
                    ))}
                  </ul>
                  {materials.files.length === 0 && (
                    <p className="flex items-center gap-2 text-xs text-[var(--dim)]">
                      <FileText className="h-4 w-4" aria-hidden="true" /> Niciun fișier încă.
                    </p>
                  )}
                </>
              )}

              {tab === 'look' && (
                <>
                  <div>
                    <label htmlFor="mat-style" className={label}>Stil vizual al plasării</label>
                    <input
                      id="mat-style"
                      className="input"
                      value={materials.lookPreferences.visualStyle}
                      onChange={(e) => onChange((prev) => ({ ...prev, lookPreferences: { ...prev.lookPreferences, visualStyle: e.target.value } }))}
                      placeholder="ex. natural, ca și cum era acolo la filmare"
                    />
                  </div>
                  <div>
                    <label htmlFor="mat-palette" className={label}>Note despre culori și lumină</label>
                    <textarea
                      id="mat-palette"
                      rows={3}
                      className="input resize-none"
                      value={materials.lookPreferences.paletteNotes}
                      onChange={(e) => onChange((prev) => ({ ...prev, lookPreferences: { ...prev.lookPreferences, paletteNotes: e.target.value } }))}
                      placeholder="ex. eticheta roșie trebuie să rămână vizibilă"
                    />
                  </div>
                  <form onSubmit={addReference} className="flex gap-2">
                    <label htmlFor="mat-ref" className="sr-only">Link de referință</label>
                    <input id="mat-ref" className="input" value={refInput} onChange={(e) => setRefInput(e.target.value)} placeholder="Link de referință (https://…)" />
                    <button type="submit" aria-label="Adaugă link" className="btn btn-ghost !px-4">
                      <Link2 className="h-4 w-4" aria-hidden="true" />
                    </button>
                  </form>
                  <ul className="space-y-2">
                    {materials.lookPreferences.references.map((r) => (
                      <Row
                        key={r}
                        title={r}
                        removeLabel={`Elimină linkul ${r}`}
                        onRemove={() => onChange((prev) => ({ ...prev, lookPreferences: { ...prev.lookPreferences, references: prev.lookPreferences.references.filter((x) => x !== r) } }))}
                      />
                    ))}
                  </ul>
                </>
              )}

              {tab === 'schedule' && (
                <>
                  <p className="text-sm text-[var(--muted)]">Intervalele din video în care produsul trebuie să apară.</p>
                  <form onSubmit={addMarker} className="space-y-3">
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label htmlFor="mat-start" className={label}>De la (mm:ss)</label>
                        <input id="mat-start" className="input font-mono" inputMode="numeric" value={start} onChange={(e) => setStart(e.target.value)} />
                      </div>
                      <div>
                        <label htmlFor="mat-end" className={label}>Până la (mm:ss)</label>
                        <input id="mat-end" className="input font-mono" inputMode="numeric" value={end} onChange={(e) => setEnd(e.target.value)} />
                      </div>
                    </div>
                    <div>
                      <label htmlFor="mat-note" className={label}>Notă (opțional)</label>
                      <input id="mat-note" className="input" value={markerNote} onChange={(e) => setMarkerNote(e.target.value)} placeholder="ex. când creatorul se așază la birou" />
                    </div>
                    <button type="submit" className="btn btn-ghost w-full">
                      <Plus className="h-4 w-4" aria-hidden="true" /> Adaugă moment
                    </button>
                  </form>
                  <ul className="space-y-2">
                    {materials.timeMarkers.map((m) => (
                      <Row
                        key={m.id}
                        title={m.label}
                        sub={m.notes}
                        removeLabel={`Elimină momentul ${m.label}`}
                        onRemove={() => onChange((prev) => ({ ...prev, timeMarkers: prev.timeMarkers.filter((x) => x.id !== m.id) }))}
                      />
                    ))}
                  </ul>
                </>
              )}
            </div>

            <div className="border-t border-[var(--line)] p-5">
              <div className="mb-2 flex justify-between text-xs text-[var(--muted)]">
                <span>Context completat</span>
                <span className="font-mono">{materials.completionPercent}%</span>
              </div>
              <div className="h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
                <motion.div
                  className="h-full rounded-full"
                  style={{ background: 'var(--grad)' }}
                  animate={{ width: `${materials.completionPercent}%` }}
                  transition={{ duration: reduce ? 0 : 0.6, ease: [0.22, 1, 0.36, 1] }}
                />
              </div>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>,
    document.body
  );
};
