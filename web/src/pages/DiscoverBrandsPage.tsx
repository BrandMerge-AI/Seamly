import React, { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Building2, CalendarClock, ExternalLink, MapPin, Sparkles, Users, Wand2, Layers } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { useAuth } from '../context/AuthContext';
import { DiscoverToolbar } from '../components/discover/DiscoverToolbar';
import { Avatar, DiscoverGrid, LiftCard, Stat, useFakeLoad } from '../components/discover/DiscoverGrid';
import { PAGE, gradientFor, initialsOf, usePlatformList, type BrandCard as Company } from '../data/platform';
import { BRAND_CAMPAIGNS, NICHES, PLACEMENTS, PLATFORMS, formatDeadline, nicheLabel, type BrandCampaign } from '../data/discover';

const SORTS = [
  { value: 'match', label: 'Potrivire' },
  { value: 'deadline', label: 'Termen apropiat' },
  { value: 'audience', label: 'Audiență țintă' },
];

const BrandCard: React.FC<{ c: BrandCampaign }> = ({ c }) => (
  <LiftCard>
    <header className="relative flex items-start gap-3">
      <Avatar initials={c.initials} gradient={c.gradient} />
      <div className="min-w-0 flex-1">
        <p className="text-xs text-[var(--muted)] truncate">{c.brand} · {c.zones.join(' · ')}</p>
        <h3 className="font-bold leading-snug">{c.title}</h3>
      </div>
    </header>
    <p className="relative text-sm text-[var(--muted)] leading-relaxed">{c.description}</p>
    <div className="relative grid grid-cols-3 gap-2">
      <Stat value={c.match + '%'} label="Potrivire" accent />
      <Stat value={c.audience} label="Audiență" />
      <Stat value={formatDeadline(c.deadline)} label="Termen" />
    </div>
    <div className="relative flex flex-wrap gap-1.5">
      <span className="chip"><Layers className="h-3 w-3" aria-hidden="true" />{c.placement}</span>
      {c.platforms.map(p => <span key={p} className="chip">{p}</span>)}
      {c.aiReady && <span className="chip !text-[var(--pink)]"><Sparkles className="h-3 w-3" aria-hidden="true" />Plasare AI</span>}
    </div>
    <div className="relative mt-auto flex gap-2 pt-1">
      <Link to="/studio" state={{ brand: c.brand, placement: c.placement }} className="btn btn-primary flex-1 !px-3">
        <Wand2 className="h-4 w-4" aria-hidden="true" /> Trimite în Studio
      </Link>
      <Link to="/agent" className="btn btn-ghost !px-3" aria-label={`Propune colaborare către ${c.brand}`}>
        Propune
      </Link>
    </div>
  </LiftCard>
);

const CompanyCard: React.FC<{ c: Company; canContact: boolean }> = ({ c, canContact }) => {
  const { user: u, profile: p } = c;
  const name = p.company_name || u.display_name;
  return (
    <LiftCard>
      <header className="relative flex items-start gap-3">
        <Avatar initials={initialsOf(name)} gradient={gradientFor(u.id)} />
        <div className="min-w-0 flex-1">
          <h3 className="font-bold leading-snug truncate">{name}</h3>
          <p className="text-xs text-[var(--muted)] truncate flex items-center gap-1">
            {p.industry}{p.headquarters && <> · <MapPin className="h-3 w-3" aria-hidden="true" />{p.headquarters}</>}
          </p>
        </div>
      </header>
      {u.bio && <p className="relative text-sm text-[var(--muted)] leading-relaxed line-clamp-3">{u.bio}</p>}
      {p.target_niches.length > 0 && (
        <div className="relative flex flex-wrap gap-1.5">
          {p.target_niches.slice(0, 4).map(n => <span key={n} className="chip" title="Nișele creatorilor care îl promovează">{n}</span>)}
        </div>
      )}
      <div className="relative mt-auto flex gap-2 pt-1">
        {canContact ? (
          <Link to={`/mesaje?cu=${u.id}`} className="btn btn-primary flex-1 !px-3" aria-label={`Scrie-i lui ${name}`}>
            <Sparkles className="h-4 w-4" aria-hidden="true" /> Propune
          </Link>
        ) : (
          <span className="btn btn-ghost flex-1 !px-3 opacity-60 cursor-not-allowed" title="Conversațiile sunt între un sponsor și un creator">Doar pentru creatori</span>
        )}
        {u.website && (
          <a href={u.website} target="_blank" rel="noopener noreferrer" className="btn btn-ghost !px-3" aria-label={`Site-ul ${name} (fereastră nouă)`}>
            <ExternalLink className="h-4 w-4" aria-hidden="true" /> Site
          </a>
        )}
      </div>
    </LiftCard>
  );
};

/** Companies from the platform API: signed-up brands plus the ones found in Selly's network (api/creator_import.py). */
const CompanyDirectory: React.FC = () => {
  const { items: all, ready, error } = usePlatformList<Company>('/brands');
  const { session } = useAuth();
  const canContact = !session || session.user.role === 'creator';
  const [search, setSearch] = useState('');
  const [industry, setIndustry] = useState('all');
  const [zone, setZone] = useState('all');
  const [sort, setSort] = useState('network');
  const [shown, setShown] = useState(PAGE);

  const industries = useMemo(() => {
    const n = new Map<string, number>();
    all.forEach(c => n.set(c.profile.industry, (n.get(c.profile.industry) ?? 0) + 1));
    return [...n].filter(([k, v]) => v >= 3 && k !== 'Other').sort((a, b) => b[1] - a[1]).map(([k]) => ({ value: k, label: k }));
  }, [all]);

  const items = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = all.filter(c =>
      (industry === 'all' || c.profile.industry === industry) &&
      (zone === 'all' || (zone === 'RO') === /rom[aâ]nia/i.test(c.profile.headquarters)) &&
      (!q || [c.profile.company_name, c.user.display_name, c.profile.industry, c.user.bio, ...c.profile.target_niches]
        .join(' ').toLowerCase().includes(q)),
    );
    // API order = sign-ups, then the import order (Selly's own partners first)
    return sort === 'name' ? list.sort((a, b) => (a.profile.company_name || a.user.display_name).localeCompare(b.profile.company_name || b.user.display_name, 'ro')) : list;
  }, [all, search, industry, zone, sort]);

  const reset = () => { setSearch(''); setIndustry('all'); setZone('all'); setShown(PAGE); };
  const page = (set: (v: string) => void) => (v: string) => { set(v); setShown(PAGE); };

  return (
    <section className="flex flex-col gap-8" aria-labelledby="companies-title">
      <header className="max-w-2xl flex flex-col gap-3 pt-10">
        <p className="eyebrow flex items-center gap-1.5"><Building2 className="h-4 w-4" aria-hidden="true" />Companii</p>
        <h2 id="companies-title" className="text-2xl sm:text-4xl font-black tracking-tight leading-[1.05]">
          Branduri care lucrează deja <span className="grad-text">cu creatori</span>.
        </h2>
        <p className="text-[var(--muted)]">
          {ready && !error ? `${all.length} companii` : 'Companii'} din România și din afară, găsite în clipurile sponsorizate ale creatorilor din rețeaua Selly.
        </p>
      </header>
      <DiscoverToolbar
        searchLabel="Caută companie"
        placeholder="ex. bancă, eMAG, telecom…"
        search={search}
        onSearch={page(setSearch)}
        groups={[
          { label: 'Domeniu', value: industry, onChange: page(setIndustry), options: industries },
          { label: 'Zonă', value: zone, onChange: page(setZone), options: [{ value: 'RO', label: 'România' }, { value: 'intl', label: 'Internațional' }] },
        ]}
        sort={sort}
        sortOptions={[{ value: 'network', label: 'Rețeaua Selly întâi' }, { value: 'name', label: 'A–Z' }]}
        onSort={setSort}
        count={`${items.length} ${items.length === 1 ? 'companie afișată' : 'companii afișate'}`}
        onReset={reset}
        dirty={Boolean(search) || industry !== 'all' || zone !== 'all'}
      />
      <DiscoverGrid
        items={items.slice(0, shown)}
        getKey={c => String(c.user.id)}
        render={c => <CompanyCard c={c} canContact={canContact} />}
        ready={ready}
        label="Companii"
        emptyTitle={error ? 'Serverul platformei nu răspunde' : 'Nicio companie pentru filtrele alese'}
        emptyText={error ? 'Pornește API-ul platformei (port 8002) și reîncarcă pagina.' : 'Încearcă alt domeniu sau altă zonă.'}
        onReset={reset}
      />
      {items.length > shown && (
        <button type="button" className="btn btn-ghost self-center" onClick={() => setShown(n => n + PAGE)}>
          Arată mai multe ({items.length - shown} rămase)
        </button>
      )}
    </section>
  );
};

export const DiscoverBrandsPage: React.FC = () => {
  const ready = useFakeLoad();
  const [search, setSearch] = useState('');
  const [niche, setNiche] = useState('all');
  const [platform, setPlatform] = useState('all');
  const [placement, setPlacement] = useState('all');
  const [sort, setSort] = useState('match');

  const items = useMemo(() => {
    const q = search.trim().toLowerCase();
    return BRAND_CAMPAIGNS.filter(c =>
      (niche === 'all' || c.niche === niche) &&
      (platform === 'all' || (c.platforms as string[]).includes(platform)) &&
      (placement === 'all' || c.placement === placement) &&
      (!q || `${c.brand} ${c.title} ${c.description} ${nicheLabel(c.niche)}`.toLowerCase().includes(q)),
    ).sort((a, b) =>
      sort === 'deadline' ? a.deadline.localeCompare(b.deadline) : sort === 'audience' ? b.audienceValue - a.audienceValue : b.match - a.match,
    );
  }, [search, niche, platform, placement, sort]);

  const reset = () => { setSearch(''); setNiche('all'); setPlatform('all'); setPlacement('all'); };
  const dirty = Boolean(search) || niche !== 'all' || platform !== 'all' || placement !== 'all';

  return (
    <PageShell>
      <section className="container-x pt-28 pb-20 flex flex-col gap-8">
        <header className="max-w-2xl flex flex-col gap-3">
          <p className="eyebrow">Descoperă branduri</p>
          <h1 className="text-3xl sm:text-5xl font-black tracking-tight leading-[1.05]">
            Branduri care vor să apară <span className="grad-text">în clipurile tale</span>.
          </h1>
          <p className="text-[var(--muted)] text-base sm:text-lg">
            Alege o campanie, trimite un clip deja filmat în Studio și AI-ul inserează produsul exact acolo unde se potrivește. Fără refilmare, cu audit de brand-safety inclus.
          </p>
          <p className="flex items-center gap-4 text-sm text-[var(--dim)]">
            <span className="inline-flex items-center gap-1.5"><Users className="h-4 w-4" aria-hidden="true" />{BRAND_CAMPAIGNS.length} campanii active</span>
            <span className="inline-flex items-center gap-1.5"><CalendarClock className="h-4 w-4" aria-hidden="true" />Actualizat azi</span>
          </p>
        </header>

        <DiscoverToolbar
          searchLabel="Caută brand sau campanie"
          placeholder="ex. Festival, Audio, Skincare…"
          search={search}
          onSearch={setSearch}
          groups={[
            { label: 'Nișă', value: niche, onChange: setNiche, options: NICHES.map(n => ({ value: n.id, label: n.label })) },
            { label: 'Platformă', value: platform, onChange: setPlatform, options: PLATFORMS.map(p => ({ value: p, label: p })) },
            { label: 'Plasare', value: placement, onChange: setPlacement, options: PLACEMENTS.map(p => ({ value: p, label: p })) },
          ]}
          sort={sort}
          sortOptions={SORTS}
          onSort={setSort}
          count={`${items.length} ${items.length === 1 ? 'campanie' : 'campanii'} afișate`}
          onReset={reset}
          dirty={dirty}
        />

        <DiscoverGrid
          items={items}
          getKey={c => c.id}
          render={c => <BrandCard c={c} />}
          ready={ready}
          label="Campanii de brand"
          emptyTitle="Nicio campanie pentru filtrele alese"
          emptyText="Încearcă altă nișă sau alt tip de plasare. Campanii noi apar zilnic."
          onReset={reset}
        />

        <CompanyDirectory />
      </section>
    </PageShell>
  );
};
