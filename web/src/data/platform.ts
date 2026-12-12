// Real profiles from the platform API (app/platform_routes.py): signed-up users plus the unclaimed creators and
// companies found by app/creator_import.py.
import { useEffect, useState } from 'react';
import { AUTH_API_URL } from '../context/AuthContext';

interface UserPublic { id: number; email: string; display_name: string; handle_or_company: string; bio: string; website: string }

export interface PartnerCard {
  user: UserPublic;
  profile: {
    niche: string; location: string; categories: string[]; total_followers: number; avg_engagement_rate: number;
    insights: { claimed?: boolean; audience_age_estimate?: string; regular_advertisers?: string[]; links?: Record<string, string> } | null;
  };
  socials: { platform: string; handle: string; profile_url: string }[];
}

export interface BrandCard {
  user: UserPublic;
  profile: { company_name: string; industry: string; headquarters: string; target_niches: string[]; social_links: Record<string, string> };
}

/** GET a list from the platform API once; `error` is set when the API is not running. */
export function usePlatformList<T>(path: string) {
  const [state, setState] = useState<{ items: T[]; ready: boolean; error: boolean }>({ items: [], ready: false, error: false });
  useEffect(() => {
    let live = true;
    fetch(AUTH_API_URL + path)
      .then(r => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((items: T[]) => live && setState({ items, ready: true, error: false }))
      .catch(() => live && setState({ items: [], ready: true, error: true }));
    return () => { live = false; };
  }, [path]);
  return state;
}

export const isUnclaimed = (u: UserPublic) => u.email.endsWith('@unclaimed.seamly');

export const initialsOf = (name: string) =>
  name.replace(/[^\p{L}\p{N} ]/gu, '').split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]).join('').toUpperCase() || '?';

const GRADIENTS = [
  'linear-gradient(135deg,#e7239c,#23e76e)', 'linear-gradient(135deg,#8e2de2,#e7239c)', 'linear-gradient(135deg,#f59e0b,#e7239c)',
  'linear-gradient(135deg,#ff512f,#dd2476)', 'linear-gradient(135deg,#00c6ff,#23e76e)', 'linear-gradient(135deg,#6366f1,#0ea5e9)',
  'linear-gradient(135deg,#23e76e,#f59e0b)', 'linear-gradient(135deg,#0072ff,#e7239c)',
];
export const gradientFor = (id: number) => GRADIENTS[id % GRADIENTS.length];

export const formatCount = (n: number) =>
  n >= 1e6 ? `${+(n / 1e6).toFixed(n >= 1e7 ? 0 : 1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}K` : String(n);

/** Grid page size: the API returns ~1,000 profiles, rendering them all at once is slow on phones. */
export const PAGE = 48;
