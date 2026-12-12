import React, { createContext, useCallback, useContext, useState } from 'react';
import type { UserRole } from '../types/agent';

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
  name?: string;
  company?: string;
}

interface AuthContextValue {
  session: SessionData | null;
  isLoading: boolean;
  loginAs: (role: UserRole, name?: string) => void;
  logout: () => void;
  /** Demo auth: no backend, no password is stored or sent anywhere. */
  login: (input: AuthInput) => Promise<SessionUser>;
  signup: (input: AuthInput) => Promise<SessionUser>;
  updateProfile: (patch: Partial<Omit<SessionUser, 'id' | 'role'>>) => void;
}

const SESSION_KEY = 'seamly_session';
const PROFILES_KEY = 'seamly_profiles_db';

const DEMO_USER: SessionUser = { id: 'usr_1', name: 'Emilia', role: 'brand', company: 'Beach, Please! Festival', handle: '@beachplease', zone: 'RO', niche: 'Muzică & Festivaluri', bio: 'Festivalul de pe plaja din Costinești, alături de Selly, Global Records și Vidra Productions. Căutăm creatori care filmează culise, concerte și roadtrip-uri.' };

const read = <T,>(key: string, fallback: T): T => {
  try {
    const raw = localStorage.getItem(key);
    return raw === null ? fallback : (JSON.parse(raw) as T);
  } catch {
    return fallback;
  }
};

/** No stored key yet → demo session (so /agent works out of the box); after logout the key holds null. */
const initialSession = (): SessionData | null => {
  const stored = read<SessionUser | null | undefined>(SESSION_KEY, undefined);
  if (stored === undefined) return { user: DEMO_USER };
  return stored ? { user: stored } : null;
};

const handleFrom = (name: string) =>
  '@' + (name.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '.').replace(/^\.|\.$/g, '') || 'utilizator');

const findProfile = (email: string, role: UserRole) =>
  read<SessionUser[]>(PROFILES_KEY, []).find(p => p.email?.toLowerCase() === email.toLowerCase() && p.role === role);

const persist = (user: SessionUser | null) => {
  localStorage.setItem(SESSION_KEY, JSON.stringify(user));
  if (!user?.email) return;
  const rest = read<SessionUser[]>(PROFILES_KEY, []).filter(p => !(p.email?.toLowerCase() === user.email!.toLowerCase() && p.role === user.role));
  localStorage.setItem(PROFILES_KEY, JSON.stringify([user, ...rest]));
};

const buildUser = ({ role, email, name, company }: AuthInput): SessionUser => {
  const existing = findProfile(email, role);
  const displayName = name?.trim() || existing?.name || email.split('@')[0].replace(/[._-]+/g, ' ');
  return {
    id: existing?.id || `${role}-${Date.now()}`,
    role,
    email: email.trim(),
    name: displayName,
    company: role === 'brand' ? company?.trim() || existing?.company || displayName : undefined,
    handle: existing?.handle || handleFrom(role === 'brand' ? company || displayName : displayName),
    zone: existing?.zone || 'RO',
    niche: existing?.niche || (role === 'creator' ? 'Tech & Muzică' : 'Muzică & Festivaluri'),
    bio:
      existing?.bio ||
      (role === 'creator'
        ? 'Creator verificat pe Seamly. Clipurile mele pot primi plasări AI de produs fără refilmare.'
        : 'Brand pe Seamly, conectat direct cu creatori verificați pentru plasări native de produs.'),
  };
};

const wait = (ms: number) => new Promise(r => setTimeout(r, ms));

export const AuthContext = createContext<AuthContextValue>({
  session: null,
  isLoading: false,
  loginAs: () => {},
  logout: () => {},
  login: async () => DEMO_USER,
  signup: async () => DEMO_USER,
  updateProfile: () => {},
});

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [session, setSession] = useState<SessionData | null>(initialSession);

  const commit = useCallback((user: SessionUser | null) => {
    persist(user);
    setSession(user ? { user } : null);
  }, []);

  const loginAs = useCallback(
    (role: UserRole, name = 'Emilia') => commit({ ...(session?.user ?? DEMO_USER), role, name }),
    [commit, session],
  );

  const logout = useCallback(() => commit(null), [commit]);

  const login = useCallback(async (input: AuthInput) => {
    await wait(650); // simulated network latency for the loading state
    const user = buildUser(input);
    commit(user);
    return user;
  }, [commit]);

  const updateProfile = useCallback<AuthContextValue['updateProfile']>(
    patch => session && commit({ ...session.user, ...patch }),
    [commit, session],
  );

  return (
    <AuthContext.Provider value={{ session, isLoading: false, loginAs, logout, login, signup: login, updateProfile }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => useContext(AuthContext);
