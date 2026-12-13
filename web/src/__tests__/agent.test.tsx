// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { extractPlacementBrief } from '../services/briefService';
import { createAgentService } from '../services/agentService';
import { createDefaultMaterialsState } from '../services/persistenceService';
import { ChatMessageList } from '../components/agent/ChatMessageList';
import { AgentMessage } from '../types/agent';

const user = (content: string, id = 'u1'): AgentMessage => ({
  id,
  sender: 'user',
  content,
  timestamp: '2026-12-12T10:00:00.000Z',
});

const MONEY = /buget|plat[ăa]|preț|factur|escrow|lei|RON|EUR|€|\$|KPI/i;

afterEach(cleanup);

describe('extractPlacementBrief', () => {
  it('is ready once product and surface are known and builds a Romanian one-paragraph brief', () => {
    const b = extractPlacementBrief(
      [user('Pune o sticlă de Coca-Cola pe pervazul din video. Fără alcool în cadru.')],
      createDefaultMaterialsState()
    );
    expect(b.ready).toBe(true);
    expect(b.product).toBe('sticlă de Coca-Cola');
    expect(b.surface).toBe('pe pervazul din video');
    expect(b.safety).toBe('Fără alcool în cadru');
    expect(b.timing).toBeNull(); // "în cadru" must not be read as a moment in the video
    expect(b.text).toContain('sticlă de Coca-Cola, pe pervazul din video');
    expect(b.text).not.toContain('\n');
    expect(b.text).not.toMatch(MONEY);
  });

  it('is not ready without a surface, and uses products and moments from the materials drawer', () => {
    const empty = extractPlacementBrief([user('Brief pentru un festival de muzică')], createDefaultMaterialsState());
    expect(empty.ready).toBe(false);
    expect(empty.isFestival).toBe(true);
    expect(empty.missing).toEqual(expect.arrayContaining(['product', 'surface']));

    const mat = createDefaultMaterialsState();
    mat.physicalItems = [{ id: 'i1', name: 'Doză Red Bull', notes: 'pe biroul creatorului' }];
    mat.timeMarkers = [{ id: 't1', label: '00:12–00:18' }];
    const withMat = extractPlacementBrief([user('Salut')], mat);
    expect(withMat.ready).toBe(true);
    expect(withMat.text).toContain('doză Red Bull');
    expect(withMat.text).toContain('00:12–00:18');
  });
});

describe('agent replies', () => {
  const run = async (text: string) => {
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('offline'))); // local model down: scripted guide
    vi.useFakeTimers();
    let out = '';
    const p = createAgentService().streamResponse(
      [user(text)],
      { conversationId: 'c', role: 'brand', materials: createDefaultMaterialsState() },
      { signal: new AbortController().signal, onToken: () => {}, onDone: (t) => (out = t), onError: () => {} }
    );
    await vi.runAllTimersAsync();
    await p;
    vi.useRealTimers();
    vi.unstubAllGlobals();
    return out;
  };

  it('streams the local model reply when it is up', async () => {
    const sent: { body: string }[] = [];
    vi.stubGlobal('fetch', (_url: string, init: { body: string }) => {
      sent.push(init);
      const chunks = ['Brief-ul e ', 'gata.'].map((t) => new TextEncoder().encode(t));
      return Promise.resolve({ ok: true, body: { getReader: () => ({ read: async () => (chunks.length ? { done: false, value: chunks.shift() } : { done: true, value: undefined }) }) } });
    });
    const tokens: string[] = [];
    let out = '';
    await createAgentService().streamResponse([user('Logo pe tricoul creatorului')],
      { conversationId: 'c', role: 'brand', materials: createDefaultMaterialsState() },
      { signal: new AbortController().signal, onToken: (t) => tokens.push(t), onDone: (t) => (out = t), onError: () => {} });
    vi.unstubAllGlobals();
    expect(out).toBe('Brief-ul e gata.');
    const body = JSON.parse(sent[0].body);
    expect(body.messages).toEqual([{ role: 'user', content: 'Logo pe tricoul creatorului' }]);
    expect(body.brief['loc în cadru']).toBe('pe tricoul creatorului');
  });

  it('asks for the missing placement fields and never talks about money', async () => {
    const reply = await run('Brief pentru un festival de muzică');
    expect(reply).toMatch(/Ce produs inserăm/);
    expect(reply).not.toMatch(MONEY);
  });

  it('confirms a ready brief and points to the Studio action', async () => {
    expect(extractPlacementBrief([user('Logo pe tricoul creatorului')], createDefaultMaterialsState()).surface).toBe(
      'pe tricoul creatorului'
    );
    const reply = await run('Logo pe tricoul creatorului');
    expect(reply).toMatch(/Trimite brief-ul în Studio/);
    expect(reply).not.toMatch(MONEY);
  });
});

describe('ChatMessageList studio action', () => {
  it('shows "Trimite brief-ul în Studio" under the last finished agent reply when the brief is ready', () => {
    const onSend = vi.fn();
    const messages: AgentMessage[] = [
      user('Logo pe tricoul creatorului'),
      { id: 'a1', sender: 'agent', content: 'Brief-ul e gata.', timestamp: '2026-12-12T10:00:01.000Z', status: 'done' },
    ];
    const brief = extractPlacementBrief(messages, createDefaultMaterialsState());
    render(
      <ChatMessageList
        role="brand"
        userName=""
        messages={messages}
        streamingContent={null}
        onSelectPrompt={() => {}}
        onRegenerate={() => {}}
        onRetryMessage={() => {}}
        onContinueMessage={() => {}}
        onFeedback={() => {}}
        brief={brief}
        onSendToStudio={onSend}
      />
    );
    fireEvent.click(screen.getByRole('button', { name: /Trimite brief-ul în Studio/ }));
    expect(onSend).toHaveBeenCalledTimes(1);
  });
});
