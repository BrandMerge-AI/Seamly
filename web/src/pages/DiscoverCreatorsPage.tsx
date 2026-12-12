import React, { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { BadgeCheck, MapPin, Sparkles, Wand2, Layers } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { DiscoverToolbar } from '../components/discover/DiscoverToolbar';
import { Avatar, DiscoverGrid, LiftCard, Stat, useFakeLoad } from '../components/discover/DiscoverGrid';
import { CREATORS, NICHES, TIERS, ZONES, nicheLabel, type Creator } from '../data/discover';

const SORTS = [
  { value: 'match', label: 'Potrivire' },
  { value: 'engagement', label: 'Engagement' },
  { value: 'followers', label: 'Urmăritori' },
];

const CreatorCard: React.FC<{ c: Creator }> = ({ c }) => (
  <LiftCard>
    <header className="relative flex items-start gap-3">
      <Avatar initials={c.initials} gradient={c.gradient} round />
      <div className="min-w-0 flex-1">
        <h3 className="font-bold leading-snug flex items-center gap-1.5">
          <span className="truncate">{c.name}</span>
          <BadgeCheck className="h-4 w-4 shrink-0 text-[var(--green)]" aria-label="Verificat" />
        </h3>
        <p className="text-xs text-[var(--muted)] truncate flex items-center gap-1">
          {c.handle} · <MapPin className="h-3 w-3" aria-hidden="true" />{c.city} ({c.zone})
        </p>
      </div>
      <span className="chip !text-[var(--green)] !border-[color-mix(in_srgb,var(--green)_35%,transparent)] shrink-0" title="Potrivire cu brandul tău">{c.match}%</span>
    </header>
    <p className="relative text-sm text-[var(--muted)] leading-relaxed">{c.bio}</p>
    <div className="relative grid grid-cols-3 gap-2">
      <Stat value={c.followers} label="Urmăritori" />
      <Stat value={c.engagement.toFixed(1) + '%'} label="Engagement" accent />
      <Stat value={c.aiPlacements} label="Plasări AI" />
    </div>
    <div className="relative flex flex-wrap gap-1.5">
      <span className="chip">{nicheLabel(c.niche)}</span>
      {c.platforms.map(p => <span key={p} className="chip">{p}</span>)}
      {c.placements.map(p => <span key={p} className="chip"><Layers className="h-3 w-3" aria-hidden="true" />{p}</span>)}
    </div>
    <div className="relative mt-auto flex gap-2 pt-1">
      <Link to="/agent" className="btn btn-primary flex-1 !px-3" aria-label={`Propune colaborare lui ${c.name}`}>
        <Sparkles className="h-4 w-4" aria-hidden="true" /> Propune colaborare
      </Link>
      <Link to="/studio" state={{ creator: c.handle }} className="btn btn-ghost !px-3" aria-label={`Testează o plasare în Studio pe un clip de ${c.name}`}>
        <Wand2 className="h-4 w-4" aria-hidden="true" /> Studio
      </Link>
    </div>
  </LiftCard>
);

export const DiscoverCreatorsPage: React.FC = () => {
  const ready = useFakeLoad();
  const [search, setSearch] = useState('');
  const [niche, setNiche] = useState('all');
  const [zone, setZone] = useState('all');
  const [tier, setTier] = useState('all');
  const [sort, setSort] = useState('match');

  const items = useMemo(() => {
    const q = search.trim().toLowerCase();
    return CREATORS.filter(c =>
      (niche === 'all' || c.niche === niche) &&
      (zone === 'all' || c.zone === zone) &&
      (tier === 'all' || c.tier === tier) &&
      (!q || `${c.name} ${c.handle} ${c.city} ${c.bio} ${nicheLabel(c.niche)}`.toLowerCase().includes(q)),
    ).sort((a, b) =>
      sort === 'engagement' ? b.engagement - a.engagement : sort === 'followers' ? b.followersValue - a.followersValue : b.match - a.match,
    );
  }, [search, niche, zone, tier, sort]);

  const reset = () => { setSearch(''); setNiche('all'); setZone('all'); setTier('all'); };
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
        </header>

        <DiscoverToolbar
          searchLabel="Caută creator sau @handle"
          placeholder="ex. Ștefan, @elena, Cluj…"
          search={search}
          onSearch={setSearch}
          groups={[
            { label: 'Nișă', value: niche, onChange: setNiche, options: NICHES.map(n => ({ value: n.id, label: n.label })) },
            { label: 'Zonă', value: zone, onChange: setZone, options: ZONES.map(z => ({ value: z, label: z })) },
            { label: 'Audiență', value: tier, onChange: setTier, options: TIERS.map(t => ({ value: t.id, label: t.label })) },
          ]}
          sort={sort}
          sortOptions={SORTS}
          onSort={setSort}
          count={`${items.length} ${items.length === 1 ? 'creator afișat' : 'creatori afișați'}`}
          onReset={reset}
          dirty={dirty}
        />

        <DiscoverGrid
          items={items}
          getKey={c => c.id}
          render={c => <CreatorCard c={c} />}
          ready={ready}
          label="Creatori"
          emptyTitle="Niciun creator pentru combinația aleasă"
          emptyText="Extinde zona sau dimensiunea audienței ca să vezi mai mulți creatori."
          onReset={reset}
        />
      </section>
    </PageShell>
  );
};
