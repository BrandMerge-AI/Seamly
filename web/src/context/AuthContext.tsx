import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import type { UserRole } from '../types/agent';
import { ZONES, type Zone } from '../data/discover';
import { clearPrivateKeys, createKeys, deriveSecrets, openPrivateKey, savePrivateKey } from '../lib/e2e';

/** Seamly platform API (api/main.py): JWT auth at /auth/*. The video gateway (port 8000) is a separate server. */
// Same machine as the site by default, so a phone opening the laptop's address reaches the laptop's API too.
// Over HTTPS (Tailscale serve) the API is reached on the same address via Vite's /api proxy, so no second port
// and no mixed content; plain http (localhost / LAN) talks to :8002 directly as before.
export const AUTH_API_URL: string = import.meta.env.VITE_API_URL
  || (location.protocol === 'https:' ? '/api' : `${location.protocol}//${location.hostname}:8002`);

export interface SessionUser {
  id: string;
  name: string;
  role: UserRole;
  email?: string;
  handle?: string;
  company?: string;
  zone?: string;
  niche?: string;
  bio?: string;
}

export interface SessionData {
  user: SessionUser;
}

export interface AuthInput {
  role: UserRole;
  email: string;
  password: string;
  name?: string;
  company?: string;
}

interface AuthContextValue {
  session: SessionData | null;
  isLoading: boolean;
  logout: () => void;
  login: (input: AuthInput) => Promise<SessionUser>;
  signup: (input: AuthInput) => Promise<SessionUser>;
  updateProfile: (patch: Partial<Omit<SessionUser, 'id' | 'role'>>) => Promise<void>;
}

const SESSION_KEY = 'seamly_session';
const TOKEN_KEY = 'seamly_token';

/** Error with a Romanian message the login form can show as is. */
export class AuthError extends Error {}

// The API calls creators "partner".
const toApiRole = (r: UserRole) => (r === 'creator' ? 'partner' : 'brand');

interface ApiUser { id: number; email: string; role: 'partner' | 'brand'; display_name: string; handle_or_company: string; bio: string }
interface ApiMe {
  user: ApiUser;
  encrypted_private_key?: string;
  partner_profile?: { niche?: string; location?: string } | null;
  brand_profile?: { company_name?: string; headquarters?: string } | null;
}

const fromApi = ({ user: u, partner_profile: p, brand_profile: b }: ApiMe): SessionUser => {
  const brand = u.role === 'brand';
  return {
    id: String(u.id),
    role: brand ? 'brand' : 'creator',
    email: u.email,
    name: u.display_name,
    company: brand ? b?.company_name || u.handle_or_company : undefined,
    handle: brand ? undefined : u.handle_or_company,
    zone: ZONES.includes((brand ? b?.headquarters : p?.location) as Zone) ? (brand ? b?.headquarters : p?.location) : 'RO', // API stores free text
    niche: p?.niche || (brand ? 'Muzică & Festivaluri' : ''),
    bio: u.bio,
  };
};

const api = async <T,>(path: string, init: RequestInit & { token?: string } = {}): Promise<T> => {
  const { token, ...rest } = init;
  let res: Response;
  try {
    res = await fetch(AUTH_API_URL + path, {
      ...rest,
      headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    });
  } catch {
    throw new AuthError(`Serverul de conturi nu răspunde (${AUTH_API_URL}). Încearcă din nou în câteva secunde.`);
  }
  if (res.ok) return res.json() as Promise<T>;
  if (res.status === 401) throw new AuthError(path === '/auth/login' ? 'Email sau parolă greșită.' : 'Sesiunea a expirat. Autentifică-te din nou.');
  if (res.status === 429) throw new AuthError('Prea multe încercări greșite. Contul e blocat 15 minute.');
  if (res.status === 409) throw new AuthError('Există deja un cont cu acest email. Autentifică-te în schimb.');
  throw new AuthError(`Cererea a eșuat (${res.status}). Încearcă din nou.`);
};

const readStored = (): SessionData | null => {
  try {
    if (!localStorage.getItem(TOKEN_KEY)) return null; // no token, no session (older demo-only sessions are dropped)
    const user = JSON.parse(localStorage.getItem(SESSION_KEY) || 'null') as SessionUser | null;
    return user ? { user } : null;
  } catch {
    return null;
  }
};

export const AuthContext = createContext<AuthContextValue>({
  session: null,
  isLoading: false,
  logout: () => {},
  login: async () => { throw new AuthError('AuthProvider lipsește.'); },
  signup: async () => { throw new AuthError('AuthProvider lipsește.'); },
  updateProfile: async () => {},
});

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [session, setSession] = useState<SessionData | null>(readStored);

  const commit = useCallback((user: SessionUser | null, token?: string) => {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    if (user) localStorage.setItem(SESSION_KEY, JSON.stringify(user));
    else { localStorage.removeItem(TOKEN_KEY); localStorage.removeItem(SESSION_KEY); }
    setSession(user ? { user } : null);
  }, []);

  // Re-check a stored token once per load: refresh the profile, or drop the session if the token is no longer valid.
  useEffect(() => {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return;
    api<ApiMe>('/auth/me', { token })
      .then((me) => commit(fromApi(me)))
      .catch((e: AuthError) => { if (e.message.startsWith('Sesiunea')) commit(null); }); // offline: keep the cached session
  }, [commit]);

  // The password stays in the browser: the server gets a key derived from it (lib/e2e.ts), and the same password
  // unlocks this account's chat encryption key.
  const secrets = async (email: string, password: string) => {
    try {
      return await deriveSecrets(email, password);
    } catch {
      throw new AuthError('Conexiunea nu e securizată: deschide Seamly prin HTTPS ca să te poți autentifica.');
    }
  };

  const signIn = useCallback(async (path: string, body: object, wrapKey: CryptoKey) => {
    const { access_token } = await api<{ access_token: string }>(path, { method: 'POST', body: JSON.stringify(body) });
    let me = await api<ApiMe>('/auth/me', { token: access_token });
    const user = fromApi(me);
    let privateKey: CryptoKey;
    if (me.encrypted_private_key) {
      privateKey = await openPrivateKey(wrapKey, me.encrypted_private_key);
    } else { // first login since encryption exists: make this account's key pair
      const k = await createKeys(wrapKey);
      me = await api<ApiMe>('/auth/keys', { method: 'PUT', token: access_token,
        body: JSON.stringify({ public_key: k.publicKey, encrypted_private_key: k.encryptedPrivateKey }) });
      privateKey = k.privateKey;
    }
    await savePrivateKey(user.id, privateKey);
    commit(user, access_token);
    return user;
  }, [commit]);

  const login = useCallback(async (i: AuthInput) => {
    const email = i.email.trim();
    const { loginKey, wrapKey } = await secrets(email, i.password);
    try {
      return await signIn('/auth/login', { email, password: loginKey }, wrapKey);
    } catch (e) {
      if (!(e instanceof AuthError) || !e.message.startsWith('Email sau')) throw e;
      // account created before browser-side keys: the server checks the old password once and switches it over
      return signIn('/auth/login', { email, password: i.password, upgrade_to: loginKey }, wrapKey);
    }
  }, [signIn]);

  const signup = useCallback(async (i: AuthInput) => {
    const email = i.email.trim();
    const { loginKey, wrapKey } = await secrets(email, i.password);
    return signIn('/auth/register', {
      email,
      password: loginKey,
      role: toApiRole(i.role),
      display_name: i.name?.trim() || email.split('@')[0],
      handle_or_company: i.role === 'brand' ? i.company?.trim() ?? '' : '',
    }, wrapKey);
  }, [signIn]);

  const logout = useCallback(() => { clearPrivateKeys().catch(() => {}); commit(null); }, [commit]);

  const updateProfile = useCallback<AuthContextValue['updateProfile']>(async (patch) => {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!session || !token) return;
    const brand = session.user.role === 'brand';
    const zone = patch.zone !== session.user.zone ? patch.zone : undefined; // don't overwrite a free-text location with the default
    const me = await api<ApiMe>('/auth/me', {
      method: 'PATCH',
      token,
      body: JSON.stringify({
        display_name: patch.name,
        bio: patch.bio,
        handle_or_company: brand ? patch.company : patch.handle,
        ...(brand ? { company_name: patch.company, headquarters: zone } : { niche: patch.niche, location: zone }),
      }),
    });
    commit({ ...fromApi(me), niche: patch.niche ?? session.user.niche }); // brands have no niche field in the API
  }, [commit, session]);

  return (
    <AuthContext.Provider value={{ session, isLoading: false, logout, login, signup, updateProfile }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => useContext(AuthContext);
