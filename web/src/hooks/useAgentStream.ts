import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AgentContext,
  AgentMessage,
  StreamSimulationMode,
} from '../types/agent';
import { agentService, isTransientError } from '../services/agentService';

const MAX_AUTO_RETRIES = 3;

export function useAgentStream(params: {
  messages: AgentMessage[];
  context: AgentContext;
  updateMessages: (updater: (prev: AgentMessage[]) => AgentMessage[]) => void;
  simulationMode?: StreamSimulationMode;
}) {
  const { messages, context, updateMessages, simulationMode = 'normal' } = params;

  const [isStreaming, setIsStreaming] = useState(false);
  const [streamingContent, setStreamingContent] = useState<string | null>(null);
  const [announcedSentence, setAnnouncedSentence] = useState<string>('');
  const [isOffline, setIsOffline] = useState<boolean>(() =>
    typeof navigator !== 'undefined' ? navigator.onLine === false : false
  );
  const [queuedPrompt, setQueuedPrompt] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const rafRef = useRef<number | null>(null);
  const latestTextRef = useRef<string>('');
  const isStreamingRef = useRef<boolean>(false);

  useEffect(() => {
    const goOffline = () => setIsOffline(true);
    const goOnline = () => setIsOffline(false);
    window.addEventListener('offline', goOffline);
    window.addEventListener('online', goOnline);
    return () => {
      window.removeEventListener('offline', goOffline);
      window.removeEventListener('online', goOnline);
    };
  }, []);

  const scheduleFrameUpdate = useCallback((nextText: string) => {
    latestTextRef.current = nextText;
    if (rafRef.current !== null) return;
    rafRef.current = requestAnimationFrame(() => {
      rafRef.current = null;
      setStreamingContent(latestTextRef.current);
    });
  }, []);

  const cancelPendingFrame = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
  }, []);

  const stop = useCallback(() => {
    if (!isStreamingRef.current) return;
    agentService.stop();
    if (abortRef.current && !abortRef.current.signal.aborted) {
      abortRef.current.abort();
    }
    abortRef.current = null;
    cancelPendingFrame();

    const partialText = latestTextRef.current;
    isStreamingRef.current = false;
    setIsStreaming(false);
    setStreamingContent(null);

    updateMessages((prev) => {
      const idx = [...prev]
        .reverse()
        .findIndex((m) => m.sender === 'agent' && m.status === 'streaming');
      if (idx === -1) return prev;
      const realIdx = prev.length - 1 - idx;
      return prev.map((m, i) =>
        i === realIdx
          ? {
              ...m,
              content: partialText || m.content,
              status: 'stopped',
            }
          : m
      );
    });
  }, [cancelPendingFrame, updateMessages]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || !isStreamingRef.current) return;
      const activeEl = document.activeElement;
      const insideDialog = Boolean(
        activeEl?.closest('[role="dialog"], [role="alertdialog"]')
      );
      if (!insideDialog) {
        e.preventDefault();
        stop();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [stop]);

  const executeStreamWithRetry = useCallback(
    async (paramsRun: {
      historySnapshot: AgentMessage[];
      agentMessageId: string;
      initialPrefix?: string;
      attempt?: number;
      mode?: StreamSimulationMode;
    }) => {
      if (isStreamingRef.current) return;

      const attempt = paramsRun.attempt ?? 0;
      const prefix = paramsRun.initialPrefix ?? '';
      const mode = paramsRun.mode ?? simulationMode;

      const controller = new AbortController();
      abortRef.current = controller;
      isStreamingRef.current = true;
      setIsStreaming(true);
      latestTextRef.current = prefix;
      setStreamingContent(prefix);

      updateMessages((prev) =>
        prev.map((m) =>
          m.id === paramsRun.agentMessageId
            ? {
                ...m,
                content: prefix,
                status: 'streaming',
                errorCode: undefined,
                errorMessage: undefined,
                retryCount: attempt,
              }
            : m
        )
      );

      await agentService.streamResponse(paramsRun.historySnapshot, context, {
        signal: controller.signal,
        initialPrefix: prefix,
        simulationMode: mode,
        onToken: (_chunk, fullText) => {
          scheduleFrameUpdate(fullText);
        },
        onSentence: (sentence) => {
          setAnnouncedSentence(sentence);
        },
        onDone: (finalText) => {
          cancelPendingFrame();
          abortRef.current = null;
          isStreamingRef.current = false;
          setIsStreaming(false);
          setStreamingContent(null);
          updateMessages((prev) =>
            prev.map((m) =>
              m.id === paramsRun.agentMessageId
                ? { ...m, content: finalText, status: 'done' }
                : m
            )
          );
        },
        onError: (err) => {
          cancelPendingFrame();
          const currentPartial = latestTextRef.current;

          if (
            err.transient &&
            isTransientError(err.code) &&
            attempt < MAX_AUTO_RETRIES &&
            mode !== 'mid_stream_interrupt'
          ) {
            const nextAttempt = attempt + 1;
            const backoffMs = Math.round(
              250 * Math.pow(2, attempt) + Math.random() * 120
            );
            updateMessages((prev) =>
              prev.map((m) =>
                m.id === paramsRun.agentMessageId
                  ? {
                      ...m,
                      content: currentPartial,
                      status: 'sending',
                      errorCode: err.code,
                      errorMessage: `Se reîncearcă… (${nextAttempt}/${MAX_AUTO_RETRIES})`,
                      retryCount: nextAttempt,
                    }
                  : m
              )
            );
            setTimeout(() => {
              abortRef.current = null;
              isStreamingRef.current = false;
              void executeStreamWithRetry({
                ...paramsRun,
                initialPrefix: currentPartial,
                attempt: nextAttempt,
              });
            }, backoffMs);
            return;
          }

          abortRef.current = null;
          isStreamingRef.current = false;
          setIsStreaming(false);
          setStreamingContent(null);
          updateMessages((prev) =>
            prev.map((m) =>
              m.id === paramsRun.agentMessageId
                ? {
                    ...m,
                    content: currentPartial,
                    status: 'error',
                    errorCode: err.code,
                    errorMessage: err.message,
                    retryCount: attempt,
                  }
                : m
            )
          );
        },
      });
    },
    [cancelPendingFrame, context, scheduleFrameUpdate, simulationMode, updateMessages]
  );

  const sendMessage = useCallback(
    async (rawText: string, modeOverride?: StreamSimulationMode) => {
      const trimmed = rawText.trim();
      if (!trimmed || isStreamingRef.current) return;

      if (typeof navigator !== 'undefined' && navigator.onLine === false) {
        setQueuedPrompt(trimmed);
        const userMsg: AgentMessage = {
          id: `usr_${Date.now()}`,
          sender: 'user',
          content: trimmed,
          timestamp: new Date().toISOString(),
          status: 'error',
          errorCode: 'NETWORK_OFFLINE',
          errorMessage:
            'Ești offline — mesajul rămâne în coadă și va fi trimis la reconectare.',
        };
        updateMessages((prev) => [...prev, userMsg]);
        return;
      }

      const now = new Date().toISOString();
      const userMsg: AgentMessage = {
        id: `usr_${Date.now()}`,
        sender: 'user',
        content: trimmed,
        timestamp: now,
        status: 'done',
      };
      const agentMsgId = `agt_${Date.now() + 1}`;
      const agentPlaceholder: AgentMessage = {
        id: agentMsgId,
        sender: 'agent',
        content: '',
        timestamp: now,
        status: 'streaming',
        retryCount: 0,
        feedback: null,
      };

      const nextHistory = [...messages, userMsg];
      updateMessages((prev) => [...prev, userMsg, agentPlaceholder]);

      await executeStreamWithRetry({
        historySnapshot: nextHistory,
        agentMessageId: agentMsgId,
        attempt: 0,
        mode: modeOverride ?? simulationMode,
      });
    },
    [executeStreamWithRetry, messages, simulationMode, updateMessages]
  );

  useEffect(() => {
    if (!isOffline && queuedPrompt && !isStreamingRef.current) {
      const promptToSend = queuedPrompt;
      setQueuedPrompt(null);
      void sendMessage(promptToSend);
    }
  }, [isOffline, queuedPrompt, sendMessage]);

  const retryMessage = useCallback(
    async (agentMessageId: string) => {
      if (isStreamingRef.current) return;
      const idx = messages.findIndex((m) => m.id === agentMessageId);
      if (idx === -1) return;
      const historyUpToTarget = messages.slice(0, idx);
      await executeStreamWithRetry({
        historySnapshot: historyUpToTarget,
        agentMessageId,
        initialPrefix: '',
        attempt: 0,
        mode: 'normal',
      });
    },
    [executeStreamWithRetry, messages]
  );

  const continueMessage = useCallback(
    async (agentMessageId: string) => {
      if (isStreamingRef.current) return;
      const target = messages.find((m) => m.id === agentMessageId);
      if (!target) return;
      await executeStreamWithRetry({
        historySnapshot: messages,
        agentMessageId,
        initialPrefix: target.content,
        attempt: 0,
        mode: 'normal',
      });
    },
    [executeStreamWithRetry, messages]
  );

  return {
    isStreaming,
    streamingContent,
    announcedSentence,
    isOffline,
    queuedPrompt,
    sendMessage,
    stop,
    retryMessage,
    continueMessage,
  };
}