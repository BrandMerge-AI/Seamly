import {
  AgentContext,
  AgentErrorCode,
  AgentMessage,
  StreamOptions,
  StreamSimulationMode,
} from '../types/agent';
import { extractPlacementBrief, PlacementBrief } from './briefService';
import { AUTH_API_URL } from '../context/AuthContext';

/** Reply from the local model (Qwen3 4B in LM Studio, via the API's /agent/chat). null = model offline. */
async function localModelStream(messages: AgentMessage[], context: AgentContext, signal: AbortSignal): Promise<ReadableStreamDefaultReader<Uint8Array> | null> {
  const b = extractPlacementBrief(messages, context.materials);
  const token = localStorage.getItem('seamly_token');
  let res: Response;
  try {
    res = await fetch(AUTH_API_URL + '/agent/chat', {
      method: 'POST', signal,
      headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: JSON.stringify({
        role: context.role,
        brief: { produs: b.product, 'loc în cadru': b.surface, moment: b.timing, public: b.audience, 'brand safety': b.safety },
        messages: messages.filter((m) => m.content.trim() && m.status !== 'error').slice(-20)
          .map((m) => ({ role: m.sender === 'agent' ? 'assistant' : 'user', content: m.content.slice(0, 4000) })),
      }),
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err;
    return null;
  }
  return res.ok && res.body ? res.body.getReader() : null;
}

export interface AgentErrorInfo {
  code: AgentErrorCode;
  message: string;
  transient: boolean;
}

export function mapErrorToRomanianMessage(code: AgentErrorCode): string {
  switch (code) {
    case 'NETWORK_OFFLINE':
      return 'Conexiunea la rețea a fost întreruptă. Mesajul este păstrat în siguranță și poate fi retrimis când revii online.';
    case 'TIMEOUT':
      return 'Răspunsul agentului a depășit timpul alocat. Poți reîncerca fără a pierde mesajul.';
    case 'RATE_LIMIT':
      return 'Ai atins temporar limita de mesaje. Te rugăm să aștepți câteva momente înainte de o nouă cerere.';
    case 'SERVER_ERROR':
      return 'A apărut o eroare de server la procesarea răspunsului. Încearcă din nou.';
    case 'INTERRUPTED':
      return 'Răspunsul a fost întrerupt înainte de finalizare.';
    case 'VALIDATION_ERROR':
      return 'Cererea nu a putut fi validată. Verifică datele introduse și încearcă din nou.';
    default:
      return 'A apărut o problemă neașteptată în timpul răspunsului.';
  }
}

export function isTransientError(code: AgentErrorCode): boolean {
  return code === 'NETWORK_OFFLINE' || code === 'TIMEOUT' || code === 'SERVER_ERROR';
}

function sleepWithSignal(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException('Aborted', 'AbortError'));
      return;
    }
    const timer = setTimeout(() => {
      cleanup();
      resolve();
    }, ms);

    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    };

    const cleanup = () => {
      signal.removeEventListener('abort', onAbort);
    };

    signal.addEventListener('abort', onAbort, { once: true });
  });
}

const QUESTIONS: Record<PlacementBrief['missing'][number], string> = {
  product:
    '**Ce produs inserăm?** (ex. o sticlă de Coca-Cola, logo-ul pe tricou, brățara festivalului). Poți adăuga și o fotografie în «Materiale → Produse».',
  surface:
    '**Unde stă în cadru?** Numește o suprafață reală din video: pervaz, masă, raft, tricoul creatorului, fundalul scenei.',
  timing:
    '**Când apare?** Tot clipul, primele secunde sau un interval exact (ex. 00:12–00:18).',
  audience: '**Cui se adresează?** Publicul creatorului și vârsta (ex. 18–24 de ani, pasionați de muzică).',
  safety:
    '**Ce evităm?** Reguli de brand safety: fără alcool în cadru, fără competitori, fără cadre cu minori etc.',
};

function buildMockReply(messages: AgentMessage[], context: AgentContext, isContinuation: boolean): string {
  const brief = extractPlacementBrief(messages, context.materials);

  if (isContinuation) {
    return (
      ` Mai departe, Studio-ul face restul automat:\n\n` +
      `- **Detectare suprafață:** găsește ${brief.surface ? 'suprafața aleasă' : 'cea mai bună suprafață'} în fiecare cadru și o urmărește pe toată durata.\n` +
      `- **Ocluzie:** dacă mâna creatorului trece prin fața produsului, produsul rămâne corect în spate.\n` +
      `- **Audit brand safety:** fiecare cadru este verificat înainte de export.`
    );
  }

  const known = [
    brief.product && `- **Produs:** ${brief.product}`,
    brief.surface && `- **Loc în cadru:** ${brief.surface}`,
    brief.timing && `- **Moment:** ${brief.timing}`,
    brief.audience && `- **Public:** ${brief.audience}`,
    brief.safety && `- **Brand safety:** ${brief.safety}`,
  ].filter(Boolean);

  if (brief.ready) {
    const optional = brief.missing.filter((k) => k === 'timing' || k === 'safety');
    return (
      `Brief-ul de plasare e gata. Iată ce am reținut:\n\n` +
      `${known.join('\n')}\n\n` +
      `### Ce face Seamly\n` +
      `- Inserează produsul direct în videoclipul deja filmat, fără editor și fără refilmare.\n` +
      `- Produsul rămâne fix pe suprafață, cu lumină, umbre și ocluzie corecte.\n` +
      `- Rulează automat auditul de brand safety înainte de export.\n\n` +
      (optional.length
        ? `Dacă vrei, mai poți preciza: ${optional.map((k) => QUESTIONS[k]).join(' ')}\n\n`
        : '') +
      `Apasă **Trimite brief-ul în Studio** ca să vezi plasarea pe video.`
    );
  }

  const intro = brief.isFestival
    ? `Super, un festival! Seamly poate pune identitatea festivalului (logo, brățară, merch) direct în clipurile deja filmate ale creatorilor, fără să le refilmeze.`
    : known.length
      ? `Am notat:\n\n${known.join('\n')}`
      : `Construim împreună un brief de plasare: Seamly inserează produsul sponsorului direct într-un video deja filmat, fără editor.`;

  const next = brief.missing
    .filter((k) => k === 'product' || k === 'surface')
    .map((k) => `- ${QUESTIONS[k]}`)
    .join('\n');

  return `${intro}\n\nCa să pregătesc brief-ul pentru Studio, am nevoie de:\n\n${next}`;
}

function tokenizeWithPunctuation(text: string): Array<{ token: string; pauseMs: number }> {
  const words = text.split(/(\s+)/).filter((w) => w.length > 0);
  return words.map((token, idx) => {
    const jitter = ((idx * 17) % 28) - 10;
    let base = 36 + jitter;
    if (/[.!?]["')\]]*$/.test(token)) base = 155 + Math.abs(jitter);
    else if (/[,;:]["')\]]*$/.test(token)) base = 85 + Math.abs(jitter);
    else if (token.includes('\n')) base = 95;
    return { token, pauseMs: Math.max(18, base) };
  });
}

export interface AgentServiceContract {
  streamResponse(
    messages: AgentMessage[],
    context: AgentContext,
    options: StreamOptions
  ): Promise<void>;
  stop(): void;
  retry(
    messageId: string,
    messages: AgentMessage[],
    context: AgentContext,
    options: StreamOptions
  ): Promise<void>;
  continue(
    messageId: string,
    messages: AgentMessage[],
    context: AgentContext,
    options: StreamOptions
  ): Promise<void>;
}

export function createAgentService(
  defaultSimulation: StreamSimulationMode = 'normal'
): AgentServiceContract {
  let activeController: AbortController | null = null;

  function stop(): void {
    if (activeController && !activeController.signal.aborted) {
      activeController.abort();
    }
    activeController = null;
  }

  async function streamResponse(
    messages: AgentMessage[],
    context: AgentContext,
    options: StreamOptions
  ): Promise<void> {
    const mode = options.simulationMode ?? defaultSimulation;
    const isContinuation = Boolean(options.initialPrefix && options.initialPrefix.length > 0);

    if (typeof navigator !== 'undefined' && navigator.onLine === false) {
      options.onError({
        code: 'NETWORK_OFFLINE',
        message: mapErrorToRomanianMessage('NETWORK_OFFLINE'),
        transient: true,
      });
      return;
    }

    if (mode === 'offline') {
      options.onError({
        code: 'NETWORK_OFFLINE',
        message: mapErrorToRomanianMessage('NETWORK_OFFLINE'),
        transient: true,
      });
      return;
    }

    if (mode === 'rate_limit_429') {
      options.onError({
        code: 'RATE_LIMIT',
        message: mapErrorToRomanianMessage('RATE_LIMIT'),
        transient: false,
      });
      return;
    }

    if (mode === 'server_500') {
      options.onError({
        code: 'SERVER_ERROR',
        message: mapErrorToRomanianMessage('SERVER_ERROR'),
        transient: true,
      });
      return;
    }

    const controller = new AbortController();
    activeController = controller;

    const onParentAbort = () => controller.abort();
    options.signal.addEventListener('abort', onParentAbort, { once: true });

    try {
      if (mode === 'timeout') {
        await sleepWithSignal(1800, controller.signal);
        options.onError({
          code: 'TIMEOUT',
          message: mapErrorToRomanianMessage('TIMEOUT'),
          transient: true,
        });
        return;
      }

      let accumulated = options.initialPrefix ?? '';
      let sentenceBuffer = '';
      const emit = (token: string) => {
        accumulated += token;
        sentenceBuffer += token;
        options.onToken(token, accumulated);
        if (/[.!?]\s*$/.test(sentenceBuffer) || sentenceBuffer.includes('\n\n')) {
          if (sentenceBuffer.trim() && options.onSentence) options.onSentence(sentenceBuffer.trim());
          sentenceBuffer = '';
        }
      };

      // Real replies come from the local model; the scripted guide below only runs when it is offline.
      const reader = mode === 'normal' && !isContinuation ? await localModelStream(messages, context, controller.signal) : null;
      if (reader) {
        const decoder = new TextDecoder();
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          const text = decoder.decode(value, { stream: true });
          if (text) emit(text);
        }
        if (sentenceBuffer.trim() && options.onSentence) options.onSentence(sentenceBuffer.trim());
        options.onDone(accumulated);
        return;
      }

      const fullGenerated = buildMockReply(messages, context, isContinuation);
      const segments = tokenizeWithPunctuation(fullGenerated);
      const stopAtIndex =
        mode === 'mid_stream_interrupt' ? Math.max(4, Math.floor(segments.length * 0.45)) : -1;

      for (let i = 0; i < segments.length; i += 1) {
        if (controller.signal.aborted) {
          throw new DOMException('Aborted', 'AbortError');
        }
        if (stopAtIndex > 0 && i === stopAtIndex) {
          options.onError({
            code: 'INTERRUPTED',
            message: mapErrorToRomanianMessage('INTERRUPTED'),
            transient: true,
          });
          return;
        }

        const seg = segments[i];
        await sleepWithSignal(seg.pauseMs, controller.signal);
        emit(seg.token);
      }

      if (sentenceBuffer.trim() && options.onSentence) {
        options.onSentence(sentenceBuffer.trim());
      }

      options.onDone(accumulated);
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        return;
      }
      options.onError({
        code: 'SERVER_ERROR',
        message: mapErrorToRomanianMessage('SERVER_ERROR'),
        transient: true,
      });
    } finally {
      options.signal.removeEventListener('abort', onParentAbort);
      if (activeController === controller) {
        activeController = null;
      }
    }
  }

  async function retry(
    _messageId: string,
    messages: AgentMessage[],
    context: AgentContext,
    options: StreamOptions
  ): Promise<void> {
    return streamResponse(messages, context, { ...options, initialPrefix: '' });
  }

  async function continueStream(
    _messageId: string,
    messages: AgentMessage[],
    context: AgentContext,
    options: StreamOptions
  ): Promise<void> {
    return streamResponse(messages, context, {
      ...options,
      initialPrefix: options.initialPrefix ?? '',
    });
  }

  return {
    streamResponse,
    stop,
    retry,
    continue: continueStream,
  };
}

export const agentService = createAgentService('normal');