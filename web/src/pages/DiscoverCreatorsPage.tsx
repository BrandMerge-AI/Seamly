import React, { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { BadgeCheck, MapPin, Sparkles, Wand2, Users } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { useAuth } from '../context/AuthContext';
import { DiscoverToolbar } from '../components/discover/DiscoverToolbar';
import { Avatar, DiscoverGrid, LiftCard, Stat } from '../components/discover/DiscoverGrid';
import { PAGE, formatCount, gradientFor, initialsOf, isUnclaimed, usePlatformList, type PartnerCard } from '../data/platform';

const SORTS = [
  { value: 'network', label: 'Rețeaua Selly întâi' },
  { value: 'followers', label: 'Urmăritori' },
  { value: 'engagement', label: 'Engagement' },
];
const TIERS = [
  { value: 'micro', label: 'Sub 100K', min: 0, max: 1e5 },
  { value: 'mid', label: '100K–1M', min: 1e5, max: 1e6 },
  { value: 'macro', label: '1M+', min: 1e6, max: Infinity },
];
const PLATFORM_NAMES: Record<string, string> = { instagram: 'Instagram', tiktok: 'TikTok', youtube: 'YouTube', facebook: 'Facebook' };
const isRo = (c: PartnerCard) => /rom[aâ]nia/i.test(c.profile.location);

const CreatorCard: React.FC<{ c: PartnerCard; canContact: boolean }> = ({ c, canContact }) => {
  const { user: u, profile: p } = c;
  const ins = p.insights ?? {};
  const unclaimed = isUnclaimed(u);
  return (
    <LiftCard>
      <header className="relative flex items-start gap-3">
        <Avatar initials={initialsOf(u.display_name)} gradient={gradientFor(u.id)} round />
        <div className="min-w-0 flex-1">
          <h3 className="font-bold leading-snug flex items-center gap-1.5">
            <span className="truncate">{u.display_name}</span>
            {!unclaimed && <BadgeCheck className="h-4 w-4 shrink-0 text-[var(--green)]" aria-label="Cont pe Seamly" />}
          </h3>
          <p className="text-xs text-[var(--muted)] truncate flex items-center gap-1">
            {u.handle_or_company}{p.location && <> · <MapPin className="h-3 w-3" aria-hidden="true" />{p.location}</>}
          </p>
        </div>
        {unclaimed && <span className="chip shrink-0" title="Profil public găsit automat; creatorul încă nu și-a revendicat contul">Nerevendicat</span>}
      </header>
      {u.bio && <p className="relative text-sm text-[var(--muted)] leading-relaxed line-clamp-3">{u.bio}</p>}
      <div className="relative grid grid-cols-3 gap-2">
        <Stat value={formatCount(p.total_followers)} label="Urmăritori" />
        <Stat value={p.avg_engagement_rate ? p.avg_engagement_rate.toFixed(1) + '%' : '–'} label="Engagement" accent />
        <Stat value={ins.audience_age_estimate ?? '–'} label="Vârstă (est.)" />
      </div>
      <div className="relative flex flex-wrap gap-1.5">
        <span className="chip">{p.niche}</span>
        {[...new Set([...c.socials.map(s => s.platform), ...Object.keys(ins.links ?? {})])].map(k => PLATFORM_NAMES[k] ?? k).map(n => <span key={n} className="chip">{n}</span>)}
        {(ins.regular_advertisers ?? []).slice(0, 3).map(a => <span key={a} className="chip" title="Apare în 2+ clipuri recente">cu {a}</span>)}
      </div>
      <div className="relative mt-auto flex gap-2 pt-1">
        {canContact ? (
          <Link to={`/mesaje?cu=${u.id}`} className="btn btn-primary flex-1 !px-3" aria-label={`Scrie-i lui ${u.display_name}`}>
            <Sparkles className="h-4 w-4" aria-hidden="true" /> Propune colaborare
          </Link>
        ) : (
          <span className="btn btn-ghost flex-1 !px-3 opacity-60 cursor-not-allowed" title="Conversațiile sunt între un sponsor și un creator">Doar pentru sponsori</span>
        )}
        <Link to="/studio" state={{ creator: u.handle_or_company }} className="btn btn-ghost !px-3" aria-label={`Testează o plasare în Studio pe un clip de ${u.display_name}`}>
          <Wand2 className="h-4 w-4" aria-hidden="true" /> Studio
        </Link>
      </div>
    </LiftCard>
  );
};

export const DiscoverCreatorsPage: React.FC = () => {
  const { items: all, ready, error } = usePlatformList<PartnerCard>('/partners');
  const { session } = useAuth();
  const canContact = !session || session.user.role === 'brand'; // logged out: the link leads through login
  const [search, setSearch] = useState('');
  const [niche, setNiche] = useState('all');
  const [zone, setZone] = useState('all');
  const [tier, setTier] = useState('all');
  const [sort, setSort] = useState('network');
  const [shown, setShown] = useState(PAGE);

  // Niche chips: the niches with at least 5 creators, most common first.
  const niches = useMemo(() => {
    const n = new Map<string, number>();
    all.forEach(c => n.set(c.profile.niche, (n.get(c.profile.niche) ?? 0) + 1));
    return [...n].filter(([k, v]) => v >= 5 && k !== 'General').sort((a, b) => b[1] - a[1]).map(([k]) => ({ value: k, label: k }));
  }, [all]);

  const items = useMemo(() => {
    const q = search.trim().toLowerCase();
    const t = TIERS.find(x => x.value === tier);
    return all.filter(c =>
      (niche === 'all' || c.profile.niche === niche) &&
      (zone === 'all' || (zone === 'RO') === isRo(c)) &&
      (!t || (c.profile.total_followers >= t.min && c.profile.total_followers < t.max)) &&
      (!q || [c.user.display_name, c.user.handle_or_company, c.profile.location, c.user.bio, c.profile.niche, ...c.profile.categories]
        .join(' ').toLowerCase().includes(q)),
    ).sort((a, b) =>
      sort === 'engagement' ? b.profile.avg_engagement_rate - a.profile.avg_engagement_rate
        : sort === 'followers' ? b.profile.total_followers - a.profile.total_followers
          : a.user.id - b.user.id, // sign-ups, then import order: Selly, 5GANG and the channels they feature first
    );
  }, [all, search, niche, zone, tier, sort]);

  const reset = () => { setSearch(''); setNiche('all'); setZone('all'); setTier('all'); setShown(PAGE); };
  const dirty = Boolean(search) || niche !== 'all' || zone !== 'all' || tier !== 'all';

  return (
    <PageShell>
      <section className="container-x pt-28 pb-20 flex flex-col gap-8">
        <header className="max-w-2xl flex flex-col gap-3">
          <p className="eyebrow">Descoperă creatori</p>
          <h1 className="text-3xl sm:text-5xl font-black tracking-tight leading-[1.05]">
            Creatori verificați, <span className="grad-text">clipuri gata de plasare</span>.
          </h1>
          <p className="text-[var(--muted)] text-base sm:text-lg">
            Filtrează după nișă, zonă și audiență. Produsul tău ajunge în clipurile lor deja filmate, așezat natural pe suprafețe, haine sau panouri.
          </p>
          {ready && !error && (
            <p className="flex items-center gap-1.5 text-sm text-[var(--dim)]">
              <Users className="h-4 w-4" aria-hidden="true" />{all.length} creatori din rețeaua Selly, cu nișa, hashtag-urile și brandurile din clipurile lor recente
            </p>
          )}
        </header>

        <DiscoverToolbar
          searchLabel="Caută creator sau @handle"
          placeholder="ex. Selly, gaming, #vlog…"
          search={search}
          onSearch={v => { setSearch(v); setShown(PAGE); }}
          groups={[
            { label: 'Nișă', value: niche, onChange: v => { setNiche(v); setShown(PAGE); }, options: niches },
            { label: 'Zonă', value: zone, onChange: v => { setZone(v); setShown(PAGE); }, options: [{ value: 'RO', label: 'România' }, { value: 'intl', label: 'Internațional' }] },
            { label: 'Audiență', value: tier, onChange: v => { setTier(v); setShown(PAGE); }, options: TIERS },
          ]}
          sort={sort}
          sortOptions={SORTS}
          onSort={setSort}
          count={`${items.length} ${items.length === 1 ? 'creator afișat' : 'creatori afișați'}`}
          onReset={reset}
          dirty={dirty}
        />

        <DiscoverGrid
          items={items.slice(0, shown)}
          getKey={c => String(c.user.id)}
          render={c => <CreatorCard c={c} canContact={canContact && String(c.user.id) !== session?.user.id} />}
          ready={ready}
          label="Creatori"
          emptyTitle={error ? 'Serverul platformei nu răspunde' : 'Niciun creator pentru combinația aleasă'}
          emptyText={error ? 'Pornește API-ul platformei (port 8002) și reîncarcă pagina.' : 'Extinde zona sau dimensiunea audienței ca să vezi mai mulți creatori.'}
          onReset={reset}
        />
        {items.length > shown && (
          <button type="button" className="btn btn-ghost self-center" onClick={() => setShown(n => n + PAGE)}>
            Arată mai mulți ({items.length - shown} rămași)
          </button>
        )}
      </section>
    </PageShell>
  );
};
