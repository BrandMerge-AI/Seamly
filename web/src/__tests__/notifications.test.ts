// @vitest-environment jsdom
import { describe as suite, expect, it } from 'vitest';
import { describe, newArrivals } from '../lib/notifications';
import type { ChatMessage, Conversation } from '../lib/chatApi';

const msg = (id: number, from: number, kind = 'text'): ChatMessage => ({ id, sender_user_id: from, kind, content: 'e2e1:a:b' } as ChatMessage);
const conv = (id: number, last: ChatMessage | null): Conversation =>
  ({ id, last_message: last, other: { display_name: 'Ana' }, unread: 1 } as unknown as Conversation);

suite('chat notifications', () => {
  it('only new messages from the other side, nothing on the first poll', () => {
    expect(newArrivals(null, [conv(1, msg(5, 2))], 1)).toEqual([]); // first poll: just records
    const seen = new Map([[1, 5], [2, 7]]);
    const out = newArrivals(seen, [conv(1, msg(6, 2)), conv(2, msg(8, 1)), conv(3, msg(1, 2)), conv(4, null)], 1);
    expect(out.map(a => a.conv.id)).toEqual([1, 3]); // conv 2: my own message; conv 3: brand new conversation
  });
  it('never puts message text in the notification', () => {
    expect(describe(msg(1, 2), 'Ana')).toBe('Mesaj nou de la Ana');
    expect(describe(msg(1, 2, 'video'), 'Ana')).toBe('Ana a încărcat clipul');
  });
});
