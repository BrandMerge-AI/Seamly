import React, { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import {
  ArrowDown,
  ArrowRight,
  Copy,
  Check,
  RotateCcw,
  ThumbsUp,
  ThumbsDown,
  Sparkles,
  Play,
  AlertCircle,
  Clapperboard,
} from 'lucide-react';
import { AgentMessage, UserRole } from '../../types/agent';
import { agentStrings } from '../../i18n/ro/agent';
import { isSafeHttpUrl } from '../../utils/sanitize';
import { ChainMark } from '../SeamlyLogo';
import type { PlacementBrief } from '../../services/briefService';

interface Props {
  role: UserRole;
  userName: string;
  messages: AgentMessage[];
  streamingContent: string | null;
  announcedSentence?: string;
  onSelectPrompt: (prompt: string) => void;
  onRegenerate: (index: number) => void;
  onRetryMessage: (messageId: string) => void;
  onContinueMessage: (messageId: string) => void;
  onFeedback: (msgId: string, val: 'up' | 'down') => void;
  brief: PlacementBrief;
  onSendToStudio: () => void;
}

function renderInlineFormatting(text: string, keyPrefix: string) {
  const openTicks = (text.match(/`/g) || []).length;
  const normalized = openTicks % 2 === 1 ? `${text}\`` : text;

  const parts = normalized.split(
    /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\((?:https?:\/\/|\/)[^)]+\))/g
  );

  return parts.map((part, idx) => {
    if (!part) return null;
    const k = `${keyPrefix}-${idx}`;

    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return (
        <strong key={k} className="font-semibold text-white">
          {part.slice(2, -2)}
        </strong>
      );
    }

    if (part.startsWith('`') && part.endsWith('`') && part.length >= 2) {
      return (
        <code
          key={k}
          className="px-1.5 py-0.5 rounded-md bg-white/10 text-[var(--green)] text-xs font-mono"
        >
          {part.slice(1, -1)}
        </code>
      );
    }

    const linkMatch = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(part);
    if (linkMatch) {
      const href = linkMatch[2];
      if (isSafeHttpUrl(href)) {
        return (
          <a
            key={k}
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="text-[var(--green)] underline underline-offset-2 hover:opacity-80"
          >
            {linkMatch[1]}
          </a>
        );
      }
      return <span key={k}>{linkMatch[1]}</span>;
    }

    return <span key={k}>{part}</span>;
  });
}

const StreamCaret: React.FC<{ reduce: boolean }> = ({ reduce }) => (
  <motion.span
    aria-hidden="true"
    className="ml-1 inline-block h-[1.05em] w-[3px] translate-y-[3px] rounded-full"
    style={{ background: 'var(--grad)' }}
    animate={reduce ? { opacity: 0.8 } : { opacity: [1, 0.15, 1] }}
    transition={reduce ? undefined : { duration: 1, repeat: Infinity, ease: 'easeInOut' }}
  />
);

const TypingDots: React.FC<{ reduce: boolean }> = ({ reduce }) => (
  <span className="inline-flex items-center gap-1.5 py-1" aria-label={agentStrings.statusTyping} role="img">
    {[0, 1, 2].map((i) => (
      <motion.span
        key={i}
        className="h-2 w-2 rounded-full"
        style={{ background: i === 1 ? 'var(--green)' : 'var(--pink)' }}
        animate={reduce ? { opacity: 0.7 } : { y: [0, -5, 0], opacity: [0.5, 1, 0.5] }}
        transition={reduce ? undefined : { duration: 0.9, repeat: Infinity, delay: i * 0.15, ease: 'easeInOut' }}
      />
    ))}
  </span>
);

const iconBtn =
  'min-h-[40px] min-w-[40px] inline-flex items-center justify-center rounded-full text-[var(--dim)] hover:text-white hover:bg-white/[0.06] transition-colors';

function renderSafeMarkdown(text: string, isStreamingCursor = false, reduceMotion = false) {
  const lines = text.split('\n');
  const lastNonEmptyIdx = lines.reduce(
    (acc, l, i) => (l.trim().length > 0 ? i : acc),
    -1
  );

  return lines.map((line, i) => {
    const showCursorHere = isStreamingCursor && i === lastNonEmptyIdx;
    const cursorEl = showCursorHere ? <StreamCaret reduce={reduceMotion} /> : null;

    if (line.startsWith('### ')) {
      return (
        <h3 key={i} className="eyebrow !text-[var(--green)] mt-3 mb-1">
          {line.replace('### ', '')}
          {cursorEl}
        </h3>
      );
    }
    const isList = line.startsWith('- ');
    const clean = isList ? line.slice(2) : line;

    if (isList) {
      return (
        <li key={i} className="ml-4 list-disc marker:text-[var(--pink)] text-white/85 leading-relaxed">
          {renderInlineFormatting(clean, `li-${i}`)}
          {cursorEl}
        </li>
      );
    }
    return clean.trim() ? (
      <p key={i} className="text-white/85 leading-relaxed">
        {renderInlineFormatting(clean, `p-${i}`)}
        {cursorEl}
      </p>
    ) : (
      <div key={i} className="h-2" />
    );
  });
}

export const ChatMessageList: React.FC<Props> = ({
  role,
  userName,
  messages,
  streamingContent,
  announcedSentence = '',
  onSelectPrompt,
  onRegenerate,
  onRetryMessage,
  onContinueMessage,
  onFeedback,
  brief,
  onSendToStudio,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [isAtBottom, setIsAtBottom] = useState(true);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const reduce = Boolean(useReducedMotion());
  const ease = [0.22, 1, 0.36, 1] as const;

  const handleScroll = () => {
    const el = containerRef.current;
    if (!el) return;
    setIsAtBottom(el.scrollHeight - el.scrollTop - el.clientHeight < 96);
  };

  useEffect(() => {
    if (isAtBottom && messages.length > 0 && containerRef.current) {
      containerRef.current.scrollTop = containerRef.current.scrollHeight;
    }
  }, [messages.length, streamingContent, isAtBottom]);

  const scrollToBottom = () => {
    if (!containerRef.current) return;
    containerRef.current.scrollTo({
      top: containerRef.current.scrollHeight,
      behavior: reduce ? 'auto' : 'smooth',
    });
    setIsAtBottom(true);
  };

  const quickPrompts = role === 'brand' ? agentStrings.promptsBrand : agentStrings.promptsCreator;
  const lastAgentIdx = messages.reduce((acc, msg, i) => (msg.sender === 'agent' ? i : acc), -1);

  return (
    <div className="relative flex min-h-0 flex-1 flex-col overflow-hidden">
      <div role="status" aria-live="polite" className="sr-only">
        {announcedSentence}
      </div>

      <div
        ref={containerRef}
        onScroll={handleScroll}
        role="log"
        aria-label="Mesaje conversație cu Agentul Seamly"
        className="flex-1 overflow-y-auto px-4 py-6 md:px-8"
      >
        <div className="mx-auto max-w-[820px] space-y-6">
          {messages.length === 0 && streamingContent === null ? (
            <motion.div
              initial="hidden"
              animate="show"
              variants={{ show: { transition: { staggerChildren: reduce ? 0 : 0.07 } } }}
              className="flex min-h-[52vh] flex-col items-center justify-center py-6 text-center"
            >
              {[
                <div key="logo" className="relative mx-auto mb-6 grid h-20 w-20 place-items-center rounded-[26px] glass">
                  <ChainMark className="h-11 w-11" corners={false} animated={!reduce} />
                </div>,
                <p key="eyebrow" className="eyebrow mb-3">
                  {agentStrings.emptyEyebrow} · {role === 'brand' ? 'Brand' : 'Creator'}
                </p>,
                <h2 key="h" className="mx-auto max-w-xl text-3xl font-black leading-[1.05] tracking-[-0.03em] md:text-[2.6rem]">
                  <span className="grad-text">
                    {role === 'brand'
                      ? agentStrings.emptyGreetingBrand(userName)
                      : agentStrings.emptyGreetingCreator(userName)}
                  </span>
                </h2>,
                <p key="sub" className="mx-auto mt-4 max-w-lg text-sm leading-relaxed text-[var(--muted)] md:text-[15px]">
                  {role === 'brand' ? agentStrings.emptySubtitleBrand : agentStrings.emptySubtitleCreator}
                </p>,
                <div key="chips" className="mx-auto mt-8 flex max-w-2xl flex-wrap justify-center gap-2">
                  {quickPrompts.map((prompt) => (
                    <motion.button
                      key={prompt}
                      type="button"
                      onClick={() => onSelectPrompt(prompt)}
                      whileHover={reduce ? undefined : { y: -2 }}
                      whileTap={reduce ? undefined : { scale: 0.97 }}
                      className="chip min-h-[44px] !px-4 text-left !text-[13px] !text-white/85 transition-colors hover:!border-[var(--pink)]/50 hover:!bg-white/[0.07]"
                    >
                      <Sparkles className="h-3.5 w-3.5 text-[var(--green)]" aria-hidden="true" />
                      <span>{prompt}</span>
                    </motion.button>
                  ))}
                </div>,
              ].map((child) => (
                <motion.div
                  key={child.key}
                  variants={{
                    hidden: reduce ? { opacity: 0 } : { opacity: 0, y: 14, filter: 'blur(6px)' },
                    show: { opacity: 1, y: 0, filter: 'blur(0px)', transition: { duration: reduce ? 0.1 : 0.6, ease } },
                  }}
                >
                  {child}
                </motion.div>
              ))}
            </motion.div>
          ) : (
            <AnimatePresence initial={false}>
              {messages.map((msg, idx) => {
                const isUser = msg.sender === 'user';
                const isStreamingMsg = !isUser && msg.status === 'streaming';
                const isStopped = !isUser && msg.status === 'stopped';
                const isError = msg.status === 'error';
                const isRetrying = !isUser && msg.status === 'sending';
                const showStudioAction =
                  !isUser && idx === lastAgentIdx && brief.ready && (msg.status === 'done' || isStopped);

                return (
                  <motion.article
                    key={msg.id}
                    layout={reduce ? false : 'position'}
                    initial={reduce ? { opacity: 0 } : { opacity: 0, y: 14, scale: 0.98 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    transition={{ duration: reduce ? 0.1 : 0.45, ease }}
                    className={`flex gap-3 ${isUser ? 'justify-end' : 'justify-start'}`}
                    aria-label={isUser ? 'Mesajul tău' : 'Răspuns Agent Seamly'}
                  >
                    {!isUser && (
                      <div className="glass mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-[12px]">
                        <ChainMark className="h-5 w-5" corners={false} />
                      </div>
                    )}

                    <div className={`min-w-0 max-w-[88%] space-y-2 md:max-w-[80%] ${isUser ? 'flex flex-col items-end' : ''}`}>
                      <div
                        className={
                          isUser
                            ? 'rounded-[22px] rounded-br-md border border-[var(--pink)]/35 bg-[linear-gradient(135deg,rgba(231,35,156,0.22),rgba(231,35,156,0.08))] px-4 py-3 text-[15px] text-white'
                            : 'glass space-y-1.5 rounded-[22px] rounded-tl-md px-4 py-3.5 text-[15px] text-white/90'
                        }
                      >
                        {isUser ? (
                          <>
                            <p className="whitespace-pre-wrap break-words">{msg.content}</p>
                            {isError && <p className="pt-1 text-xs text-[var(--pink)]">{msg.errorMessage || 'Netrimis'}</p>}
                          </>
                        ) : isStreamingMsg && streamingContent !== null ? (
                          streamingContent.length > 0 ? (
                            renderSafeMarkdown(streamingContent, true, reduce)
                          ) : (
                            <TypingDots reduce={reduce} />
                          )
                        ) : isRetrying && !msg.content ? (
                          <span className="inline-flex items-center gap-2 text-xs text-[var(--muted)]">
                            <TypingDots reduce={reduce} />
                            {msg.errorMessage}
                          </span>
                        ) : (
                          renderSafeMarkdown(msg.content, false, reduce)
                        )}

                        {isStopped && (
                          <div className="pt-2">
                            <span className="chip !py-0.5 !text-[11px]">Generare oprită</span>
                          </div>
                        )}

                        {!isUser && isError && (
                          <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--line)] pt-2.5">
                            <div className="flex items-center gap-1.5 text-xs text-[var(--pink)]">
                              <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                              <span>{msg.errorMessage || 'A apărut o eroare.'}</span>
                            </div>
                            <button
                              type="button"
                              onClick={() => onRetryMessage(msg.id)}
                              aria-label="Reîncearcă răspunsul agentului"
                              className="btn btn-ghost !min-h-[40px] !px-4 !text-xs"
                            >
                              <RotateCcw className="h-3.5 w-3.5 text-[var(--green)]" aria-hidden="true" />
                              <span>Reîncearcă</span>
                            </button>
                          </div>
                        )}
                      </div>

                      {showStudioAction && (
                        <motion.div
                          initial={reduce ? { opacity: 0 } : { opacity: 0, y: 8 }}
                          animate={{ opacity: 1, y: 0 }}
                          transition={{ duration: reduce ? 0.1 : 0.5, delay: reduce ? 0 : 0.15, ease }}
                          className="card flex flex-col gap-3 !rounded-[22px] p-4 sm:flex-row sm:items-center"
                        >
                          <div className="flex min-w-0 flex-1 items-start gap-3">
                            <span className="grid h-10 w-10 shrink-0 place-items-center rounded-[12px]" style={{ background: 'var(--grad)' }}>
                              <Clapperboard className="h-5 w-5 text-white" aria-hidden="true" />
                            </span>
                            <div className="min-w-0">
                              <p className="eyebrow !text-[var(--green)]">{agentStrings.briefReady}</p>
                              <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-[var(--muted)]">{brief.text}</p>
                            </div>
                          </div>
                          <button type="button" onClick={onSendToStudio} className="btn btn-primary shrink-0">
                            {agentStrings.sendToStudio}
                            <ArrowRight className="h-4 w-4" aria-hidden="true" />
                          </button>
                        </motion.div>
                      )}

                      {!isUser && !isStreamingMsg && msg.content.trim().length > 0 && (
                        <div className="flex flex-wrap items-center gap-0.5">
                          {isStopped && (
                            <button
                              type="button"
                              onClick={() => onContinueMessage(msg.id)}
                              aria-label="Continuă generarea răspunsului"
                              className="inline-flex min-h-[40px] items-center gap-1.5 rounded-full px-3 text-xs font-semibold text-[var(--green)] hover:bg-white/[0.06]"
                            >
                              <Play className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Continuă</span>
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => {
                              void navigator.clipboard?.writeText(msg.content);
                              setCopiedId(msg.id);
                              setTimeout(() => setCopiedId(null), 1500);
                            }}
                            aria-label={copiedId === msg.id ? 'Copiat' : 'Copiază răspunsul'}
                            className={iconBtn}
                          >
                            {copiedId === msg.id ? (
                              <Check className="h-4 w-4 text-[var(--green)]" aria-hidden="true" />
                            ) : (
                              <Copy className="h-4 w-4" aria-hidden="true" />
                            )}
                          </button>
                          <button type="button" onClick={() => onRegenerate(idx)} aria-label="Regenerează răspunsul" className={iconBtn}>
                            <RotateCcw className="h-4 w-4" aria-hidden="true" />
                          </button>
                          <button
                            type="button"
                            onClick={() => onFeedback(msg.id, 'up')}
                            aria-label="Feedback pozitiv"
                            aria-pressed={msg.feedback === 'up'}
                            className={`${iconBtn} ${msg.feedback === 'up' ? '!text-[var(--green)]' : ''}`}
                          >
                            <ThumbsUp className="h-4 w-4" aria-hidden="true" />
                          </button>
                          <button
                            type="button"
                            onClick={() => onFeedback(msg.id, 'down')}
                            aria-label="Feedback negativ"
                            aria-pressed={msg.feedback === 'down'}
                            className={`${iconBtn} ${msg.feedback === 'down' ? '!text-[var(--pink)]' : ''}`}
                          >
                            <ThumbsDown className="h-4 w-4" aria-hidden="true" />
                          </button>
                        </div>
                      )}
                    </div>
                  </motion.article>
                );
              })}
            </AnimatePresence>
          )}
        </div>
      </div>

      <AnimatePresence>
        {!isAtBottom && (
          <motion.button
            type="button"
            onClick={scrollToBottom}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 8 }}
            style={{ x: '-50%' }}
            className="glass absolute bottom-3 left-1/2 inline-flex min-h-[40px] items-center gap-1.5 rounded-full px-4 text-xs font-medium"
          >
            <ArrowDown className="h-3.5 w-3.5 text-[var(--green)]" aria-hidden="true" />
            <span>{agentStrings.jumpToLatest}</span>
          </motion.button>
        )}
      </AnimatePresence>
    </div>
  );
};
