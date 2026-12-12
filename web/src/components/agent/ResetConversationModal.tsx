import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { motion, AnimatePresence, useReducedMotion } from 'framer-motion';
import { AlertTriangle, X } from 'lucide-react';

interface Props {
  isOpen: boolean;
  triggerRef: React.RefObject<HTMLElement | null>;
  onConfirm: (includeMaterials: boolean) => void;
  onCancel: () => void;
}

export const ResetConversationModal: React.FC<Props> = ({
  isOpen,
  triggerRef,
  onConfirm,
  onCancel,
}) => {
  const [includeMaterials, setIncludeMaterials] = useState(false);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const cancelBtnRef = useRef<HTMLButtonElement | null>(null);
  const prefersReducedMotion = useReducedMotion();

  useEffect(() => {
    if (!isOpen) return;
    setIncludeMaterials(false);
    cancelBtnRef.current?.focus();

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onCancel();
        return;
      }

      if (e.key === 'Tab' && dialogRef.current) {
        const focusables = dialogRef.current.querySelectorAll<HTMLElement>(
          'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'
        );
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];

        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      triggerRef.current?.focus();
    };
  }, [isOpen, onCancel, triggerRef]);

  // portal: PageShell's <main> is a z-10 stacking context, which would put overlays under the floating navbar
  return createPortal(
    <AnimatePresence>
      {isOpen && (
        <div className="fixed inset-0 z-[70] flex items-center justify-center p-4">
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: prefersReducedMotion ? 0.1 : 0.18 }}
            onClick={onCancel}
            aria-hidden="true"
            className="fixed inset-0 bg-black/65 backdrop-blur-[4px]"
          />

          <motion.div
            ref={dialogRef}
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="reset-dialog-title"
            aria-describedby="reset-dialog-desc"
            initial={prefersReducedMotion ? { opacity: 0 } : { opacity: 0, scale: 0.97 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={prefersReducedMotion ? { opacity: 0 } : { opacity: 0, scale: 0.97 }}
            transition={{ duration: prefersReducedMotion ? 0.1 : 0.18 }}
            className="glass relative z-10 w-full max-w-md space-y-4 rounded-[var(--radius)] bg-[var(--bg-2)]/85 p-6"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <span className="w-10 h-10 rounded-[12px] bg-[var(--pink)]/15 border border-[var(--pink)]/35 flex items-center justify-center shrink-0">
                  <AlertTriangle className="w-5 h-5 text-[var(--pink)]" aria-hidden="true" />
                </span>
                <h2 id="reset-dialog-title" className="text-base font-bold text-white">
                  Resetează conversația
                </h2>
              </div>

              <button
                type="button"
                onClick={onCancel}
                aria-label="Închide dialogul de resetare"
                className="grid h-11 w-11 place-items-center rounded-full text-[var(--muted)] hover:bg-white/5 hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <p id="reset-dialog-desc" className="text-sm text-[var(--muted)] leading-relaxed">
              Această acțiune șterge mesajele din conversația curentă și feedback-ul asociat
              acestora. Vei avea la dispoziție 8 secunde pentru a anula.
            </p>

            <label className="flex items-start gap-3 p-3 rounded-2xl bg-white/[0.04] border border-[var(--line)] cursor-pointer min-h-[44px]">
              <input
                type="checkbox"
                checked={includeMaterials}
                onChange={(e) => setIncludeMaterials(e.target.checked)}
                className="mt-0.5 w-4 h-4 accent-[var(--pink)] rounded"
              />
              <span className="text-xs text-white/80 leading-relaxed">
                Șterge și materialele, fișierele și preferințele din panoul lateral pentru această
                conversație
              </span>
            </label>

            <div className="flex items-center justify-end gap-2.5 pt-2">
              <button
                ref={cancelBtnRef}
                type="button"
                onClick={onCancel}
                className="btn btn-ghost"
              >
                Anulează
              </button>
              <button
                type="button"
                onClick={() => onConfirm(includeMaterials)}
                className="btn btn-primary"
              >
                Confirmă resetarea
              </button>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>,
    document.body
  );
};