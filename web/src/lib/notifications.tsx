// Chat notifications for the whole site: one poll of /chat/conversations feeds the navbar badge, the tab title,
// in-app toasts and (if allowed) system notifications. Notifications name who wrote, never the text: messages
// are end-to-end encrypted and the OS notification centre should not get a readable copy.
import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { Bell, X } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { chatApi, type ChatMessage, type Conversation } from './chatApi';

const POLL_MS = 10000;
const supported = typeof window !== 'undefined' && 'Notification' in window;

export function describe(m: ChatMessage, who: string): string {
  if (m.kind === 'result') return m.attachment_url ? `Plasarea pentru ${who} e gata` : `Generarea plasării pentru ${who} a eșuat`;
  if (m.kind === 'generation') return `${who} a pornit generarea plasării`;
  return m.kind === 'video' ? `${who} a încărcat clipul`
    : m.kind === 'asset' ? `${who} a adăugat o poză în brief`
      : m.kind === 'brief' ? `${who} a actualizat brief-ul`
        : `Mesaj nou de la ${who}`;
}

/** Messages from the other side that arrived since the last poll (first poll only records where we are). */
export function newArrivals(seen: Map<number, number> | null, convs: Conversation[], myId: number) {
  const out: { conv: Conversation; msg: ChatMessage }[] = [];
  for (const c of convs) {
    const m = c.last_message;
    if (seen && m && m.id > (seen.get(c.id) ?? 0) && m.sender_user_id !== myId) out.push({ conv: c, msg: m });
  }
  return out;
}

interface Toast { id: number; text: string; to: string }
interface Ctx { unread: number; permission: NotificationPermission | 'unsupported'; enable: () => void }
const NotificationsContext = createContext<Ctx>({ unread: 0, permission: 'unsupported', enable: () => {} });
export const useNotifications = () => useContext(NotificationsContext);

let swReg: Promise<ServiceWorkerRegistration | null> | null = null;
const registration = () => (swReg ??= 'serviceWorker' in navigator
  ? navigator.serviceWorker.register('/sw.js').then(() => navigator.serviceWorker.ready, () => null)
  : Promise.resolve(null));

async function systemNotify(title: string, to: string, tag: string) {
  const options = { body: 'Deschide Seamly ca să vezi (criptat end-to-end).', tag, icon: '/favicon.svg', data: { url: to } };
  const reg = await registration();
  if (reg) return reg.showNotification(title, options); // the only way on Android Chrome
  const n = new Notification(title, options);
  n.onclick = () => { window.focus(); location.assign(to); };
}

export const NotificationsProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { session } = useAuth();
  const myId = session ? Number(session.user.id) : null;
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const [unread, setUnread] = useState(0);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [permission, setPermission] = useState<Ctx['permission']>(supported ? Notification.permission : 'unsupported');
  const seen = useRef<Map<number, number> | null>(null);
  const here = useRef(pathname);
  here.current = pathname;

  const enable = useCallback(() => {
    if (!supported) return;
    Notification.requestPermission().then(p => { setPermission(p); if (p === 'granted') registration(); });
  }, []);

  useEffect(() => {
    seen.current = null;
    if (myId === null) { setUnread(0); return; }
    if (supported && Notification.permission === 'granted') registration();
    let live = true;
    const tick = async () => {
      let convs: Conversation[];
      try { convs = await chatApi<Conversation[]>('/conversations'); } catch { return; }
      if (!live) return;
      setUnread(convs.reduce((s, c) => s + c.unread, 0));
      // the API has no background worker: whoever has Seamly open moves a running placement forward (and saves it)
      convs.filter(c => c.brief.generation?.status === 'running')
        .forEach(c => chatApi(`/conversations/${c.id}/generation`).catch(() => {}));
      for (const { conv, msg } of newArrivals(seen.current, convs, myId)) {
        const to = `/mesaje/${conv.id}`;
        if (here.current === to && document.visibilityState === 'visible') continue; // already looking at it
        const text = describe(msg, conv.other.display_name);
        setToasts(t => [...t.slice(-2), { id: msg.id, text, to }]);
        setTimeout(() => setToasts(t => t.filter(x => x.id !== msg.id)), 8000);
        if (supported && Notification.permission === 'granted' && document.visibilityState !== 'visible') {
          systemNotify(text, to, `seamly-${conv.id}`).catch(() => {});
        }
      }
      seen.current = new Map(convs.map(c => [c.id, c.last_message?.id ?? 0]));
    };
    tick();
    const t = setInterval(tick, POLL_MS);
    return () => { live = false; clearInterval(t); };
  }, [myId]);

  useEffect(() => { // "(2) Seamly" in the tab title
    const base = document.title.replace(/^\(\d+\+?\) /, '');
    document.title = unread ? `(${unread > 9 ? '9+' : unread}) ${base}` : base;
  }, [unread, pathname]);

  useEffect(() => { // clicking a system notification while the tab is open: the service worker posts the URL
    if (!('serviceWorker' in navigator)) return;
    const onMsg = (e: MessageEvent) => typeof e.data?.open === 'string' && navigate(e.data.open);
    navigator.serviceWorker.addEventListener('message', onMsg);
    return () => navigator.serviceWorker.removeEventListener('message', onMsg);
  }, [navigate]);

  return (
    <NotificationsContext.Provider value={{ unread, permission, enable }}>
      {children}
      <div aria-live="polite" className="fixed bottom-4 right-4 left-4 sm:left-auto z-[60] flex flex-col gap-2 sm:w-[340px] pointer-events-none">
        {toasts.map(t => (
          <div key={t.id} className="pointer-events-auto card !bg-[#14141d] flex items-center gap-3 p-3 shadow-[0_20px_40px_-10px_rgba(0,0,0,.8)]">
            <Bell className="h-4 w-4 shrink-0 text-[var(--pink)]" aria-hidden="true" />
            <Link to={t.to} onClick={() => setToasts(x => x.filter(y => y.id !== t.id))} className="flex-1 text-sm font-medium hover:underline">{t.text}</Link>
            <button type="button" aria-label="Închide notificarea" onClick={() => setToasts(x => x.filter(y => y.id !== t.id))}
              className="grid place-items-center h-8 w-8 rounded-full hover:bg-white/[.08]"><X className="h-4 w-4" aria-hidden="true" /></button>
          </div>
        ))}
      </div>
    </NotificationsContext.Provider>
  );
};
