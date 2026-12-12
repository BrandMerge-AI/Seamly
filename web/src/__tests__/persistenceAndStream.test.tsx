// @vitest-environment jsdom
import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, act, cleanup } from '@testing-library/react';
import {
  buildStorageKey,
  createPersistenceService,
  STORAGE_PREFIX,
} from '../services/persistenceService';
import { createAgentService } from '../services/agentService';
import { usePersistedConversation } from '../hooks/usePersistedConversation';
import { useAgentStream } from '../hooks/useAgentStream';
import { AgentContext, Conversation } from '../types/agent';

describe('persistenceService', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('salvează și încarcă izolat pe utilizator fără scurgeri între conturi', () => {
    const svc = createPersistenceService();
    const convA: Conversation[] = [
      {
        id: 'c1',
        title: 'Campanie User A',
        role: 'brand',
        createdAt: '2026-12-12T10:00:00.000Z',
        updatedAt: '2026-12-12T10:00:00.000Z',
        messages: [
          {
            id: 'm1',
            sender: 'user',
            content: 'Mesaj privat A',
            timestamp: '2026-12-12T10:00:00.000Z',
            feedback: 'up',
          },
        ],
      },
    ];

    expect(svc.save('user_a', 'conversations', convA)).toBe(true);
    expect(svc.load<Conversation[]>('user_a', 'conversations')?.[0].title).toBe('Campanie User A');
    expect(svc.load<Conversation[]>('user_b', 'conversations')).toBeNull();
  });

  it('migrează date dintr-o versiune veche (v0) și ignoră JSON corupt fără crash', () => {
    const svc = createPersistenceService();
    const key = buildStorageKey('user_1', 'conversations');

    window.localStorage.setItem(
      key,
      JSON.stringify({
        items: [
          {
            id: 'legacy_1',
            title: 'Conversație veche',
            role: 'creator',
            messages: [],
          },
        ],
      })
    );

    const migrated = svc.load<Conversation[]>('user_1', 'conversations');
    expect(migrated?.[0].id).toBe('legacy_1');
    expect(migrated?.[0].role).toBe('creator');

    window.localStorage.setItem(key, '{corupt_json_invalid');
    expect(() => svc.load('user_1', 'conversations')).not.toThrow();
    expect(svc.load('user_1', 'conversations')).toBeNull();
  });

  it('gestionează QuotaExceededError discret și notifică ascultătorii', () => {
    const svc = createPersistenceService();
    const notices: string[] = [];
    svc.subscribeNotices((n) => notices.push(n.message));

    const quotaErr = new DOMException('Quota exceeded', 'QuotaExceededError');
    const realSetItem = Storage.prototype.setItem;
    // the 1-byte availability probe still fits; only real payloads hit the quota
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (this: Storage, k: string, v: string) {
      if (k.includes('__probe__')) return realSetItem.call(this, k, v);
      throw quotaErr;
    });

    const ok = svc.save('user_1', `${STORAGE_PREFIX}` as never, []);
    expect(ok).toBe(false);
    expect(notices).toContain('Spațiul local este plin');
    vi.restoreAllMocks();
  });
});

function Harness({
  mode = 'normal',
}: {
  mode?: 'normal' | 'mid_stream_interrupt' | 'server_500';
}) {
  const persisted = usePersistedConversation({ userId: 'u_test', initialRole: 'brand' });
  const ctx: AgentContext = {
    conversationId: persisted.activeConversation.id,
    role: persisted.activeConversation.role,
    materials: persisted.activeMaterials,
  };
  const stream = useAgentStream({
    messages: persisted.activeConversation.messages,
    context: ctx,
    updateMessages: persisted.updateMessages,
    simulationMode: mode,
  });

  return (
    <div>
      <button type="button" onClick={() => void stream.sendMessage('Generează plan')}>
        Trimite test
      </button>
      <button type="button" onClick={stream.stop}>
        Oprește test
      </button>
      <button type="button" onClick={() => persisted.resetConversation()}>
        Resetează test
      </button>
      {persisted.pendingReset && (
        <button type="button" onClick={persisted.undoResetConversation}>
          Anulează
        </button>
      )}
      <div data-testid="msg-count">{persisted.activeConversation.messages.length}</div>
      <div data-testid="streaming-preview">{stream.streamingContent ?? ''}</div>
      <div data-testid="messages-dump">
        {persisted.activeConversation.messages
          .map((m) => `${m.sender}:${m.status}:${m.content}`)
          .join('|')}
      </div>
    </div>
  );
}

describe('Streaming, Stop, Retry și Reset', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it('oprește streaming-ul la mijloc păstrând textul parțial și suportă Esc', async () => {
    render(<Harness mode="normal" />);
    fireEvent.click(screen.getByText('Trimite test'));

    await act(async () => {
      await vi.advanceTimersByTimeAsync(180);
    });

    fireEvent.keyDown(window, { key: 'Escape' });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(50);
    });

    const dump = screen.getByTestId('messages-dump').textContent || '';
    expect(dump).toContain('agent:stopped:');
  });

  it('resetează conversația și permite Undo înainte de ștergerea definitivă', async () => {
    render(<Harness mode="normal" />);
    fireEvent.click(screen.getByText('Trimite test'));

    await act(async () => {
      await vi.advanceTimersByTimeAsync(120);
    });
    expect(Number(screen.getByTestId('msg-count').textContent)).toBeGreaterThanOrEqual(2);

    fireEvent.click(screen.getByText('Resetează test'));
    expect(screen.getByTestId('msg-count').textContent).toBe('0');

    fireEvent.click(screen.getByText('Anulează'));
    expect(Number(screen.getByTestId('msg-count').textContent)).toBeGreaterThanOrEqual(2);
  });

  it('oprește backoff-ul automat la maxim 3 încercări pe eroare de server', async () => {
    const svc = createAgentService('server_500');
    const onError = vi.fn();
    const controller = new AbortController();

    await svc.streamResponse(
      [
        {
          id: 'u1',
          sender: 'user',
          content: 'Salut',
          timestamp: '2026-12-12T10:00:00.000Z',
        },
      ],
      {
        conversationId: 'c1',
        role: 'brand',
        materials: {
          activeTab: 'files',
          activeCategory: 'files',
          lookPreferences: { visualStyle: '', paletteNotes: '', references: [] },
          physicalItems: [],
          timeMarkers: [],
          publishingPreferences: { channels: [] },
          files: [],
          completionPercent: 0,
        },
      },
      {
        signal: controller.signal,
        onToken: () => {},
        onDone: () => {},
        onError,
      }
    );

    expect(onError).toHaveBeenCalledTimes(1);
    expect(onError).toHaveBeenCalledWith(
      expect.objectContaining({ code: 'SERVER_ERROR', transient: true })
    );
  });
});