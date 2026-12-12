// Creator <-> sponsor chat on the platform API (app/chat_routes.py). Uses the login token from AuthContext.
import { useEffect, useState } from 'react';
import { AUTH_API_URL } from '../context/AuthContext';

export interface ChatUser {
  id: number; display_name: string; handle_or_company: string; role: 'brand' | 'partner'; bio: string; website: string;
  unclaimed: boolean; public_key: string;
}
export interface ChatMessage {
  id: number; sender_user_id: number | null; sender_role: 'brand' | 'partner'; content: string; created_at: string;
  kind: 'text' | 'brief' | 'asset' | 'video'; attachment_url: string | null;
}
export interface Brief {
  requirements?: string; product?: string; placement?: string;
  assets?: { url: string; name: string }[];
  video?: { url: string; name: string; uploaded_at: string };
}
export interface Conversation {
  id: number; other: ChatUser; my_role: 'brand' | 'partner'; my_public_key: string; brief: Brief;
  last_message: ChatMessage | null; unread: number; updated_at: string;
}

const ERRORS: Record<number, string> = {
  401: 'Sesiunea a expirat. Autentifică-te din nou.',
  403: 'Nu ai voie să faci asta în conversația asta.',
  404: 'Conversația nu există.',
  409: 'Celălalt cont nu și-a activat încă criptarea (trebuie să se autentifice o dată).',
  429: 'Prea multe încercări. Așteaptă puțin.',
  413: 'Fișierul e prea mare.',
  415: 'Tip de fișier neacceptat.',
};

export async function chatApi<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = localStorage.getItem('seamly_token');
  let res: Response;
  try {
    res = await fetch(AUTH_API_URL + '/chat' + path, {
      ...init,
      headers: {
        ...(init.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
    });
  } catch {
    throw new Error('Serverul platformei nu răspunde. Încearcă din nou în câteva secunde.');
  }
  if (!res.ok) throw new Error(ERRORS[res.status] ?? `Cererea a eșuat (${res.status}).`);
  return res.json() as Promise<T>;
}

/** Full URL of a brief file (the API returns signed /chat/files/... links that expire after a few hours). */
export const mediaUrl = (path: string) => AUTH_API_URL + path;

/** Total unread messages for the navbar badge; polls while logged in. */
export function useUnreadCount(loggedIn: boolean, everyMs = 20000) {
  const [n, setN] = useState(0);
  useEffect(() => {
    if (!loggedIn) { setN(0); return; }
    let live = true;
    const tick = () => chatApi<Conversation[]>('/conversations')
      .then(cs => live && setN(cs.reduce((s, c) => s + c.unread, 0)))
      .catch(() => {});
    tick();
    const t = setInterval(tick, everyMs);
    return () => { live = false; clearInterval(t); };
  }, [loggedIn, everyMs]);
  return n;
}

/** Upload files with a progress callback (0–1); fetch has no upload progress and source videos can be gigabytes. */
export function chatUpload<T>(path: string, form: FormData, onProgress: (f: number) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open('POST', AUTH_API_URL + '/chat' + path);
    const token = localStorage.getItem('seamly_token');
    if (token) x.setRequestHeader('Authorization', `Bearer ${token}`);
    x.upload.onprogress = e => e.lengthComputable && onProgress(e.loaded / e.total);
    x.onload = () => (x.status < 300 ? resolve(JSON.parse(x.responseText) as T)
      : reject(new Error(ERRORS[x.status] ?? `Încărcarea a eșuat (${x.status}).`)));
    x.onerror = () => reject(new Error('Serverul platformei nu răspunde.'));
    x.send(form);
  });
}
