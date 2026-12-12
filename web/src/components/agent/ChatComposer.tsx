import React, { useEffect } from 'react';
import { ArrowUp, Paperclip, Square } from 'lucide-react';
import { StreamSimulationMode } from '../../types/agent';
import { agentStrings } from '../../i18n/ro/agent';

interface Props {
  value: string;
  onChange: (text: string) => void;
  isStreaming: boolean;
  contextCount: number;
  simulationMode: StreamSimulationMode;
  onSimulationModeChange: (m: StreamSimulationMode) => void;
  onSend: (text: string) => void;
  onStop: () => void;
  onOpenMaterials: () => void;
  textareaRef: React.RefObject<HTMLTextAreaElement | null>;
}

const MAX_CHARS = 2000;

export const ChatComposer: React.FC<Props> = ({
  value,
  onChange,
  isStreaming,
  contextCount,
  simulationMode,
  onSimulationModeChange,
  onSend,
  onStop,
  onOpenMaterials,
  textareaRef,
}) => {
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [value, textareaRef]);

  const submit = (e?: React.FormEvent) => {
    e?.preventDefault();
    if (isStreaming) return;
    const text = value.trim();
    if (!text) return;
    onSend(text);
  };

  return (
    <div className="px-3 pb-3 pt-2 md:px-6 md:pb-5">
      <form
        onSubmit={submit}
        className="glass mx-auto flex max-w-[820px] items-end gap-1.5 rounded-[24px] p-2 transition-[border-color,box-shadow] duration-300 focus-within:border-[var(--green)]/50 focus-within:shadow-[0_0_0_4px_rgba(35,231,110,0.08)]"
      >
        <button
          type="button"
          onClick={onOpenMaterials}
          aria-label={`${agentStrings.attachQuickLabel}, ${contextCount} elemente`}
          className="relative grid h-11 w-11 shrink-0 place-items-center rounded-full text-[var(--muted)] transition-colors hover:bg-white/[0.07] hover:text-white"
        >
          <Paperclip className="h-5 w-5" aria-hidden="true" />
          {contextCount > 0 && (
            <span
              aria-hidden="true"
              className="absolute right-1 top-1 grid h-4 min-w-4 place-items-center rounded-full px-1 text-[10px] font-bold text-[#07070b]"
              style={{ background: 'var(--grad)' }}
            >
              {contextCount}
            </span>
          )}
        </button>

        <label htmlFor="agent-composer" className="sr-only">
          {agentStrings.composerLabel}
        </label>
        <textarea
          id="agent-composer"
          ref={textareaRef}
          rows={1}
          maxLength={MAX_CHARS}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
          placeholder={agentStrings.composerPlaceholder}
          // the pill shows focus via focus-within; the global :focus-visible outline is unlayered and beats utilities
          style={{ outline: 'none' }}
          className="max-h-40 min-h-[44px] flex-1 resize-none bg-transparent px-1 py-[11px] text-[15px] leading-snug text-white placeholder:text-[var(--dim)]"
        />

        {import.meta.env.DEV && (
          <select
            aria-label="Simulare eroare streaming"
            value={simulationMode}
            onChange={(e) => onSimulationModeChange(e.target.value as StreamSimulationMode)}
            className="hidden h-11 rounded-full border border-[var(--line)] bg-transparent px-2 font-mono text-[11px] text-[var(--dim)] lg:block"
          >
            <option value="normal">mock: normal</option>
            <option value="mid_stream_interrupt">mock: întrerupt</option>
            <option value="timeout">mock: timeout</option>
            <option value="rate_limit_429">mock: 429</option>
            <option value="server_500">mock: 500</option>
            <option value="offline">mock: offline</option>
          </select>
        )}

        {isStreaming ? (
          <button
            type="button"
            onClick={onStop}
            aria-label="Oprește generarea"
            className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-white/10 text-white transition-colors hover:bg-white/15"
          >
            <Square className="h-4 w-4 fill-current" aria-hidden="true" />
          </button>
        ) : (
          <button
            type="submit"
            disabled={!value.trim()}
            aria-label={agentStrings.sendMessage}
            className="grid h-11 w-11 shrink-0 place-items-center rounded-full text-white shadow-[0_10px_30px_-8px_rgba(231,35,156,0.7)] transition-[transform,opacity] duration-300 hover:-translate-y-0.5 disabled:translate-y-0 disabled:opacity-30 disabled:shadow-none"
            style={{ background: 'var(--grad)' }}
          >
            <ArrowUp className="h-5 w-5" strokeWidth={2.5} aria-hidden="true" />
          </button>
        )}
      </form>
      <p className="mx-auto mt-2 hidden max-w-[820px] text-center font-mono text-[10px] uppercase tracking-[0.16em] text-[var(--dim)] sm:block">
        Enter trimite · Shift+Enter rând nou · Esc oprește
      </p>
    </div>
  );
};
