import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, Bell, Film, ImageIcon, Lock, MessageCircle, Send, ShieldCheck, Wand2 } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { Avatar } from '../components/discover/DiscoverGrid';
import { StudioBrief } from '../components/chat/StudioBrief';
import { useAuth } from '../context/AuthContext';
import { chatApi, mediaUrl, type ChatMessage, type Conversation } from '../lib/chatApi';
import { conversationKey, decryptText, e2eAvailable, encryptText, loadPrivateKey, safetyCode } from '../lib/e2e';
import { gradientFor, initialsOf } from '../data/platform';
import { useNotifications } from '../lib/notifications';

type Shown = ChatMessage & { text: string | null }; // text = decrypted chat text (null: cannot be decrypted)

const time = (iso: string) => new Date(iso.endsWith('Z') ? iso : iso + 'Z').toLocaleString('ro-RO', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
const preview = (m: ChatMessage | null) =>
  !m ? 'Conversație nouă' : m.kind === 'asset' ? 'Poză pentru brief' : m.kind === 'video' ? 'Clip încărcat' : m.kind === 'brief' ? 'Brief actualizat' : m.kind === 'generation' ? 'Generare pornită' : m.kind === 'result' ? (m.attachment_url ? 'Plasarea e gata' : 'Generarea a eșuat') : 'Mesaj criptat';

export const MessagesPage: React.FC = () => {
  const { session } = useAuth();
  const me = session!.user; // route is protected
  const { id } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [convs, setConvs] = useState<Conversation[] | null>(null);
  const [privateKey, setPrivateKey] = useState<CryptoKey | null | undefined>(undefined);
  const [error, setError] = useState('');
  const [briefOpen, setBriefOpen] = useState(false);
  const notify = useNotifications();
  const active = convs?.find(c => String(c.id) === id) ?? null;

  useEffect(() => { loadPrivateKey(me.id).then(k => setPrivateKey(k ?? null), () => setPrivateKey(null)); }, [me.id]);

  const refreshList = useCallback(() => chatApi<Conversation[]>('/conversations').then(c => { setConvs(c); setError(''); }, e => setError(e.message)), []);
  useEffect(() => { refreshList(); const t = setInterval(refreshList, 10000); return () => clearInterval(t); }, [refreshList]);

  // /mesaje?cu=<user id> (from Discover): open or create that conversation
  useEffect(() => {
    const other = params.get('cu');
    if (!other) return;
    chatApi<Conversation>('/conversations', { method: 'POST', body: JSON.stringify({ user_id: Number(other) }) })
      .then(c => { setConvs(cs => [c, ...(cs ?? []).filter(x => x.id !== c.id)]); navigate(`/mesaje/${c.id}`, { replace: true }); },
        e => setError(e.message === 'Cererea a eșuat (422).' ? 'Conversațiile sunt între un sponsor și un creator.' : e.message));
  }, [params, navigate]);

  const updateConv = useCallback((c: Conversation) => setConvs(cs => (cs ?? []).map(x => (x.id === c.id ? c : x))), []);

  return (
    <PageShell footer={false}>
      <section className="container-x pt-24 pb-4 h-[100svh] flex flex-col gap-3">
        {error && <p role="alert" className="text-sm text-[#ff6b8b]">{error}</p>}
        <div className={`flex-1 min-h-0 grid gap-3 ${briefOpen && active ? 'lg:grid-cols-[280px_1fr] xl:grid-cols-[280px_1fr_360px]' : 'lg:grid-cols-[300px_1fr]'}`}>
          <nav aria-label="Conversații" className={`card p-2 overflow-y-auto min-h-0 ${active ? 'hidden lg:block' : ''}`}>
            <h1 className="px-3 pt-2 pb-3 text-lg font-bold flex items-center gap-2"><MessageCircle className="h-5 w-5" aria-hidden="true" />Mesaje</h1>
            {notify.permission === 'default' && (
              <button type="button" onClick={notify.enable} className="mx-1 mb-2 w-[calc(100%-0.5rem)] rounded-2xl border border-[var(--line)] p-3 text-left text-sm hover:bg-white/[.06] flex gap-2">
                <Bell className="h-4 w-4 shrink-0 mt-0.5 text-[var(--pink)]" aria-hidden="true" />
                <span><span className="font-semibold">Activează notificările</span><span className="block text-xs text-[var(--muted)]">Afli de mesaje noi și când Seamly e în fundal.</span></span>
              </button>
            )}
            {notify.permission === 'denied' && (
              <p className="mx-3 mb-2 text-xs text-[var(--dim)]">Notificările sunt blocate în browser; le poți permite din lacătul de lângă adresă.</p>
            )}
            {convs === null ? <p className="px-3 text-sm text-[var(--muted)]">Se încarcă…</p> : convs.length === 0 ? (
              <p className="px-3 text-sm text-[var(--muted)] leading-relaxed">
                Nicio conversație încă. Pornește una din <Link className="underline" to={me.role === 'brand' ? '/descopera/creatori' : '/descopera/branduri'}>{me.role === 'brand' ? 'Descoperă creatori' : 'Descoperă branduri'}</Link>.
              </p>
            ) : (
              <ul className="flex flex-col gap-1">
                {convs.map(c => (
                  <li key={c.id}>
                    <Link to={`/mesaje/${c.id}`} aria-current={c.id === active?.id ? 'page' : undefined}
                      className={`flex items-center gap-3 rounded-2xl p-3 min-h-[56px] hover:bg-white/[.06] ${c.id === active?.id ? 'bg-white/[.08]' : ''}`}>
                      <Avatar initials={initialsOf(c.other.display_name)} gradient={gradientFor(c.other.id)} round size="h-10 w-10 text-sm" />
                      <span className="min-w-0 flex-1">
                        <span className="block font-semibold truncate">{c.other.display_name}</span>
                        <span className="block text-xs text-[var(--muted)] truncate">{preview(c.last_message)}</span>
                      </span>
                      {c.unread > 0 && <span className="chip !text-white !bg-[var(--pink)] !border-transparent" aria-label={`${c.unread} necitite`}>{c.unread}</span>}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </nav>

          {active ? (
            <Thread key={active.id} conv={active} myId={Number(me.id)} privateKey={privateKey} briefOpen={briefOpen}
              onToggleBrief={() => setBriefOpen(o => !o)} onRead={refreshList} />
          ) : (
            <div className="card hidden lg:grid place-items-center text-center p-8 text-[var(--muted)]">
              <p className="max-w-sm flex flex-col items-center gap-3">
                <Lock className="h-8 w-8" aria-hidden="true" />
                Alege o conversație. Mesajele sunt criptate end-to-end: doar tu și celălalt le puteți citi.
              </p>
            </div>
          )}

          {active && briefOpen && (
            <div className="fixed inset-0 z-50 bg-black/60 p-3 pt-20 flex justify-end xl:static xl:z-auto xl:bg-transparent xl:p-0 xl:pt-0 min-h-0">
              <StudioBrief conv={active} onChange={updateConv} onClose={() => setBriefOpen(false)} />
            </div>
          )}
        </div>
      </section>
    </PageShell>
  );
};

const Thread: React.FC<{
  conv: Conversation; myId: number; privateKey: CryptoKey | null | undefined; briefOpen: boolean;
  onToggleBrief: () => void; onRead: () => void;
}> = ({ conv, myId, privateKey, briefOpen, onToggleBrief, onRead }) => {
  const [msgs, setMsgs] = useState<Shown[]>([]);
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [code, setCode] = useState<string | null>(null);
  const lastId = useRef(0);
  const bottom = useRef<HTMLDivElement>(null);
  const other = conv.other;

  const key = useMemo(() => (privateKey && other.public_key ? conversationKey(privateKey, other.public_key, conv.id) : null),
    [privateKey, other.public_key, conv.id]);

  const blocked = !e2eAvailable() ? 'Conexiunea nu e securizată (HTTPS), așa că mesajele criptate nu pot fi trimise.'
    : privateKey === null ? 'Cheia de criptare lipsește din browserul ăsta: ieși din cont și autentifică-te din nou.'
      : other.unclaimed ? `${other.display_name} nu și-a revendicat încă profilul, deci nu are cum să citească mesajele. Poți pregăti brief-ul între timp.`
        : !other.public_key ? `${other.display_name} trebuie să se autentifice o dată pe Seamly ca să-și activeze criptarea.` : '';

  const poll = useCallback(async () => {
    if (privateKey === undefined) return;
    try {
      const fresh = await chatApi<ChatMessage[]>(`/conversations/${conv.id}/messages?after=${lastId.current}`);
      setError('');
      if (!fresh.length) return;
      lastId.current = fresh[fresh.length - 1].id;
      const k = key ? await key : null;
      const shown = await Promise.all(fresh.map(async m => ({ ...m, text: m.kind === 'text' && k ? await decryptText(k, m.content) : null })));
      setMsgs(ms => [...ms, ...shown.filter(m => !ms.some(x => x.id === m.id))]);
      onRead();
    } catch (e) { setError((e as Error).message); }
  }, [conv.id, key, privateKey, onRead]);

  useEffect(() => { poll(); const t = setInterval(poll, 3000); return () => clearInterval(t); }, [poll]);
  useEffect(() => { bottom.current?.scrollIntoView({ block: 'end' }); }, [msgs.length]);

  const send = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const text = draft.trim();
    if (!text || !key || sending) return;
    setSending(true); setError('');
    try {
      await chatApi(`/conversations/${conv.id}/messages`, { method: 'POST', body: JSON.stringify({ content: await encryptText(await key, text) }) });
      setDraft('');
      await poll();
    } catch (err) { setError((err as Error).message); } finally { setSending(false); }
  };

  const showCode = async () => setCode(conv.my_public_key && other.public_key ? await safetyCode(conv.my_public_key, other.public_key) : null);

  return (
    <article className="card min-h-0 flex flex-col overflow-hidden" aria-label={`Conversația cu ${other.display_name}`}>
      <header className="flex items-center gap-3 p-3 border-b border-[var(--line)]">
        <Link to="/mesaje" className="btn btn-ghost !min-h-[40px] !px-2.5 lg:hidden" aria-label="Înapoi la conversații"><ArrowLeft className="h-4 w-4" aria-hidden="true" /></Link>
        <Avatar initials={initialsOf(other.display_name)} gradient={gradientFor(other.id)} round size="h-10 w-10 text-sm" />
        <div className="min-w-0 flex-1">
          <h2 className="font-bold truncate">{other.display_name}</h2>
          <button type="button" onClick={showCode} className="text-xs text-[var(--green)] inline-flex items-center gap-1 hover:underline" title="Compară codul cu celălalt: dacă e identic, nimeni nu a interceptat conversația">
            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />{code ? `Cod de siguranță: ${code}` : `${other.role === 'brand' ? 'Sponsor' : 'Creator'} · criptat end-to-end`}
          </button>
        </div>
        <button type="button" onClick={onToggleBrief} aria-pressed={briefOpen} className={`btn ${briefOpen ? 'btn-primary' : 'btn-ghost'} !min-h-[40px] !px-3`}>
          <Wand2 className="h-4 w-4" aria-hidden="true" /> Studio
        </button>
      </header>

      <ol className="flex-1 min-h-0 overflow-y-auto p-4 flex flex-col gap-2" aria-live="polite">
        {msgs.map(m => {
          const mine = m.sender_user_id === myId;
          if (m.kind === 'brief' || m.kind === 'generation' || (m.kind === 'result' && !m.attachment_url) || (m.kind === 'text' && !m.content.startsWith('e2e1:'))) {
            return <li key={m.id} className="self-center text-xs text-[var(--dim)] text-center max-w-md">{m.kind === 'brief' ? `${mine ? 'Ai actualizat' : 'Sponsorul a actualizat'} brief-ul Studio` : m.content} · {time(m.created_at)}</li>;
          }
          if (m.kind === 'result') {
            return (
              <li key={m.id} className="self-center flex flex-col items-center gap-1">
                <button type="button" onClick={onToggleBrief} className="rounded-2xl px-3.5 py-2 text-sm bg-[var(--green)]/15 border border-[var(--green)]/40 inline-flex items-center gap-1.5">
                  <Wand2 className="h-4 w-4" aria-hidden="true" />{m.content} Deschide Studio
                </button>
                <span className="text-[0.68rem] text-[var(--dim)]">{time(m.created_at)}</span>
              </li>
            );
          }
          return (
            <li key={m.id} className={`max-w-[80%] flex flex-col gap-1 ${mine ? 'self-end items-end' : 'self-start items-start'}`}>
              <div className={`rounded-2xl px-3.5 py-2 text-sm whitespace-pre-wrap break-words ${mine ? 'bg-[var(--pink)] text-white' : 'bg-white/[.07]'}`}>
                {m.kind === 'asset' && m.attachment_url ? (
                  <a href={mediaUrl(m.attachment_url)} target="_blank" rel="noopener noreferrer" className="flex flex-col gap-1">
                    <img src={mediaUrl(m.attachment_url)} alt={m.content} className="max-h-48 rounded-xl" />
                    <span className="inline-flex items-center gap-1 text-xs opacity-80"><ImageIcon className="h-3 w-3" aria-hidden="true" />{m.content}</span>
                  </a>
                ) : m.kind === 'video' ? (
                  <button type="button" onClick={onToggleBrief} className="inline-flex items-center gap-1.5"><Film className="h-4 w-4" aria-hidden="true" />Clip încărcat: {m.content}</button>
                ) : m.text ?? <span className="italic opacity-70 inline-flex items-center gap-1"><Lock className="h-3 w-3" aria-hidden="true" />Mesaj care nu poate fi decriptat pe acest dispozitiv</span>}
              </div>
              <span className="text-[0.68rem] text-[var(--dim)]">{time(m.created_at)}</span>
            </li>
          );
        })}
        <div ref={bottom} />
      </ol>

      {error && <p role="alert" className="px-4 text-sm text-[#ff6b8b]">{error}</p>}
      {blocked ? (
        <p className="m-3 rounded-xl border border-[var(--line)] p-3 text-sm text-[var(--muted)] flex gap-2"><Lock className="h-4 w-4 shrink-0" aria-hidden="true" />{blocked}</p>
      ) : (
        <form onSubmit={send} className="flex items-end gap-2 p-3 border-t border-[var(--line)]">
          <label htmlFor="chat-draft" className="sr-only">Mesaj către {other.display_name}</label>
          <textarea id="chat-draft" rows={1} maxLength={4000} value={draft} onChange={e => setDraft(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } }}
            placeholder="Scrie un mesaj criptat…" className="input flex-1 min-h-[44px] max-h-40 resize-y" />
          <button type="submit" disabled={!draft.trim() || sending} className="btn btn-primary !min-h-[44px] !px-4" aria-label="Trimite">
            <Send className="h-4 w-4" aria-hidden="true" />
          </button>
        </form>
      )}
    </article>
  );
};
