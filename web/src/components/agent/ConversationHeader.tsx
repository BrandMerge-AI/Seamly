import React, { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import { PanelLeft, Paperclip, MoreHorizontal, RotateCcw, Trash2, Repeat } from 'lucide-react';
import { UserRole } from '../../types/agent';
import { agentStrings } from '../../i18n/ro/agent';
import { AUTH_API_URL } from '../../context/AuthContext';

interface Props {
  title: string;
  role: UserRole;
  contextCount: number;
  briefReady: boolean;
  materialsButtonRef: React.RefObject<HTMLButtonElement | null>;
  resetButtonRef: React.RefObject<HTMLButtonElement | null>;
  onOpenSidebar: () => void;
  onOpenMaterials: () => void;
  onToggleRole: () => void;
  onRequestReset: () => void;
  onClearAllLocalData: () => void;
}

const menuItem =
  'flex min-h-[44px] w-full items-center gap-2.5 rounded-xl px-3 text-left text-sm hover:bg-white/[0.07] focus-visible:bg-white/[0.07]';

export const ConversationHeader: React.FC<Props> = ({
  title,
  role,
  contextCount,
  briefReady,
  materialsButtonRef,
  resetButtonRef,
  onOpenSidebar,
  onOpenMaterials,
  onToggleRole,
  onRequestReset,
  onClearAllLocalData,
}) => {
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const reduce = useReducedMotion();

  useEffect(() => {
    if (!menuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (!menuRef.current?.contains(e.target as Node)) setMenuOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setMenuOpen(false);
    document.addEventListener('mousedown', onDown);
    window.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      window.removeEventListener('keydown', onKey);
    };
  }, [menuOpen]);

  const [model, setModel] = useState<{ online: boolean; model: string } | null>(null);
  useEffect(() => {
    fetch(AUTH_API_URL + '/agent/status').then((r) => r.json()).then(setModel, () => setModel(null));
  }, []);

  return (
    <header className="relative z-20 flex h-16 shrink-0 items-center justify-between gap-2 border-b border-[var(--line)] px-3 md:px-5">
      <div className="flex min-w-0 items-center gap-2">
        <button
          type="button"
          onClick={onOpenSidebar}
          aria-label="Deschide istoricul conversațiilor"
          className="grid h-11 w-11 shrink-0 place-items-center rounded-full text-[var(--muted)] hover:bg-white/[0.07] hover:text-white lg:hidden"
        >
          <PanelLeft className="h-5 w-5" aria-hidden="true" />
        </button>
        <div className="min-w-0">
          <p className="eyebrow hidden !text-[10px] sm:block">
            {briefReady ? (
              <span className="text-[var(--green)]">● {agentStrings.briefReady}</span>
            ) : (
              <>Agent Seamly · brief în lucru</>
            )}
            <span className="ml-2 normal-case tracking-normal text-[var(--dim)]" title={model?.online ? 'Modelul rulează pe calculatorul nostru, nu în cloud' : 'Modelul local e oprit: răspunde ghidul scriptat'}>
              · {model?.online ? `${model.model}, local` : 'ghid scriptat'}
            </span>
          </p>
          <h1 className="truncate text-[15px] font-bold tracking-[-0.01em] md:text-base">{title}</h1>
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-1.5">
        <button
          type="button"
          onClick={onToggleRole}
          title="Comută rolul Brand / Creator (conversație nouă)"
          aria-label={`Rol curent: ${role === 'brand' ? 'Brand' : 'Creator'}. Comută rolul și începe o conversație nouă`}
          className="chip hidden min-h-[40px] !px-3.5 font-mono !text-[11px] uppercase tracking-[0.14em] hover:!text-white sm:inline-flex"
        >
          <Repeat className="h-3.5 w-3.5 text-[var(--green)]" aria-hidden="true" />
          {role === 'brand' ? 'Brand' : 'Creator'}
        </button>

        <button
          ref={materialsButtonRef}
          type="button"
          onClick={onOpenMaterials}
          aria-label={`${agentStrings.materialsButton}, ${contextCount} elemente adăugate`}
          className="btn btn-ghost !min-h-[40px] !px-3.5 !text-[13px]"
        >
          <Paperclip className="h-4 w-4 text-[var(--green)]" aria-hidden="true" />
          <span className="hidden sm:inline">{agentStrings.materialsButton}</span>
          {contextCount > 0 && (
            <span className="rounded-full px-2 py-0.5 text-[11px] font-bold text-[#07070b]" style={{ background: 'var(--grad)' }}>
              {contextCount}
            </span>
          )}
        </button>

        <div className="relative" ref={menuRef}>
          <button
            ref={resetButtonRef}
            type="button"
            onClick={() => setMenuOpen((o) => !o)}
            aria-expanded={menuOpen}
            aria-haspopup="menu"
            aria-label="Mai multe opțiuni conversație"
            className="grid h-10 w-10 place-items-center rounded-full border border-[var(--line)] bg-white/[0.04] text-[var(--muted)] hover:text-white"
          >
            <MoreHorizontal className="h-4 w-4" aria-hidden="true" />
          </button>
          <AnimatePresence>
            {menuOpen && (
              <motion.div
                role="menu"
                initial={reduce ? { opacity: 0 } : { opacity: 0, y: -6, scale: 0.97 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={reduce ? { opacity: 0 } : { opacity: 0, y: -6, scale: 0.97 }}
                transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
                className="glass absolute right-0 mt-2 w-64 origin-top-right space-y-0.5 rounded-[20px] bg-[var(--bg-2)]/90 p-1.5"
              >
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setMenuOpen(false);
                    onToggleRole();
                  }}
                  className={`${menuItem} sm:hidden`}
                >
                  <Repeat className="h-4 w-4 text-[var(--green)]" aria-hidden="true" />
                  Comută pe {role === 'brand' ? 'Creator' : 'Brand'}
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setMenuOpen(false);
                    onRequestReset();
                  }}
                  className={menuItem}
                >
                  <RotateCcw className="h-4 w-4 text-[var(--pink)]" aria-hidden="true" />
                  Resetează conversația
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setMenuOpen(false);
                    onClearAllLocalData();
                  }}
                  className={`${menuItem} text-[var(--pink)]`}
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                  Șterge toate datele locale
                </button>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>
    </header>
  );
};
