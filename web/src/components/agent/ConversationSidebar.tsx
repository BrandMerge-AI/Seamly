import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { motion, AnimatePresence, useReducedMotion } from 'framer-motion';
import { Plus, Search, Trash2, X } from 'lucide-react';
import { Conversation } from '../../types/agent';
import { agentStrings } from '../../i18n/ro/agent';

interface Props {
  isOpen: boolean;
  conversations: Conversation[];
  activeId: string;
  onSelect: (id: string) => void;
  onNew: () => void;
  onDelete: (id: string) => void;
  onClose: () => void;
}

function relativeTime(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime();
  const min = Math.round(diff / 60000);
  if (!Number.isFinite(min) || min < 1) return 'acum';
  if (min < 60) return `acum ${min} min`;
  const h = Math.round(min / 60);
  if (h < 24) return `acum ${h} h`;
  return new Date(iso).toLocaleDateString('ro-RO', { day: 'numeric', month: 'short' });
}

const SidebarBody: React.FC<Props & { inDrawer: boolean }> = ({
  inDrawer,
  conversations,
  activeId,
  onSelect,
  onNew,
  onDelete,
  onClose,
}) => {
  const [query, setQuery] = useState('');
  const reduce = useReducedMotion();
  const q = query.trim().toLowerCase();
  const filtered = q
    ? conversations.filter(
        (c) => c.title.toLowerCase().includes(q) || c.messages.some((m) => m.content.toLowerCase().includes(q))
      )
    : conversations;
  const after = () => inDrawer && onClose();

  return (
    <div className="flex h-full flex-col gap-4 p-4">
      <div className="flex items-center justify-between">
        <p className="eyebrow">Conversații</p>
        {inDrawer && (
          <button
            type="button"
            onClick={onClose}
            aria-label="Închide istoricul conversațiilor"
            className="grid h-10 w-10 place-items-center rounded-full text-[var(--muted)] hover:bg-white/5 hover:text-white"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        )}
      </div>

      <button
        type="button"
        onClick={() => {
          onNew();
          after();
        }}
        className="btn btn-primary w-full"
      >
        <Plus className="h-4 w-4" strokeWidth={2.5} aria-hidden="true" />
        {agentStrings.newChat}
      </button>

      <div className="relative">
        <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--dim)]" aria-hidden="true" />
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={agentStrings.searchConversations}
          aria-label={agentStrings.searchConversations}
          className="input !pl-10 text-sm"
        />
      </div>

      <ul className="-mr-2 flex-1 space-y-1 overflow-y-auto pr-2" aria-label="Istoric conversații">
        {filtered.length === 0 && (
          <li className="py-8 text-center text-xs text-[var(--dim)]">{agentStrings.noConversationsFound}</li>
        )}
        {filtered.map((conv) => {
          const active = conv.id === activeId;
          return (
            <li key={conv.id} className="group relative">
              {active && (
                <motion.span
                  layoutId={inDrawer ? 'conv-active-d' : 'conv-active'}
                  className="absolute inset-0 rounded-2xl border border-[var(--line)] bg-white/[0.07]"
                  transition={{ duration: reduce ? 0 : 0.4, ease: [0.22, 1, 0.36, 1] }}
                />
              )}
              <button
                type="button"
                onClick={() => {
                  onSelect(conv.id);
                  after();
                }}
                aria-current={active ? 'true' : undefined}
                className={`relative flex min-h-[52px] w-full flex-col justify-center rounded-2xl py-2 pl-4 pr-11 text-left transition-colors ${
                  active ? 'text-white' : 'text-[var(--muted)] hover:bg-white/[0.04] hover:text-white'
                }`}
              >
                {active && (
                  <span aria-hidden="true" className="absolute left-1.5 top-1/2 h-5 w-[3px] -translate-y-1/2 rounded-full" style={{ background: 'var(--grad)' }} />
                )}
                <span className="truncate text-sm font-medium">{conv.title}</span>
                <span className="font-mono text-[10px] uppercase tracking-[0.12em] text-[var(--dim)]">
                  {conv.messages.length} mesaje · {relativeTime(conv.updatedAt)}
                </span>
              </button>
              <button
                type="button"
                onClick={() => onDelete(conv.id)}
                aria-label={`${agentStrings.deleteConversation}: ${conv.title}`}
                className="absolute right-1.5 top-1/2 grid h-9 w-9 -translate-y-1/2 place-items-center rounded-full text-[var(--dim)] opacity-100 transition-opacity hover:text-[var(--pink)] focus:opacity-100 lg:opacity-0 lg:group-hover:opacity-100"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </li>
          );
        })}
      </ul>

      <p className="border-t border-[var(--line)] pt-3 text-[11px] text-[var(--dim)]">
        Conversațiile se salvează local în browser.
      </p>
    </div>
  );
};

export const ConversationSidebar: React.FC<Props> = (props) => {
  const { isOpen, onClose } = props;
  const reduce = useReducedMotion();
  const panelRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    const prev = document.activeElement as HTMLElement | null;
    panelRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('keydown', onKey);
      prev?.focus();
    };
  }, [isOpen, onClose]);

  return (
    <>
      <aside className="glass hidden w-[280px] shrink-0 overflow-hidden rounded-[var(--radius)] lg:block" aria-label="Istoric conversații">
        <SidebarBody {...props} inDrawer={false} />
      </aside>

      {createPortal(
      <AnimatePresence>
        {isOpen && (
          <div className="fixed inset-0 z-[60] flex lg:hidden">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={onClose}
              aria-hidden="true"
              className="absolute inset-0 bg-black/60 backdrop-blur-[3px]"
            />
            <motion.div
              ref={panelRef}
              tabIndex={-1}
              role="dialog"
              aria-modal="true"
              aria-label="Istoric conversații"
              initial={reduce ? { opacity: 0 } : { x: '-100%' }}
              animate={reduce ? { opacity: 1 } : { x: 0 }}
              exit={reduce ? { opacity: 0 } : { x: '-100%' }}
              transition={{ duration: reduce ? 0.1 : 0.4, ease: [0.22, 1, 0.36, 1] }}
              className="glass relative m-2 h-[calc(100%-1rem)] w-[min(320px,calc(100%-3rem))] overflow-hidden rounded-[var(--radius)] bg-[var(--bg-2)]/85 outline-none"
            >
              <SidebarBody {...props} inDrawer />
            </motion.div>
          </div>
        )}
      </AnimatePresence>,
      document.body
      )}
    </>
  );
};
