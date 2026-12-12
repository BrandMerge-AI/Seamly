import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { AnimatePresence, MotionConfig, motion } from 'framer-motion';
import { ArrowRight, BadgeCheck, LogIn, LogOut, MapPin, Play, ShieldCheck, Sparkles, Wand2 } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { Avatar, Stat } from '../components/discover/DiscoverGrid';
import { useAuth, type SessionUser } from '../context/AuthContext';
import { ZONES } from '../data/discover';

const initialsOf = (s: string) => s.split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]?.toUpperCase()).join('') || 'S';

const PORTFOLIO = [
  { title: 'Setup de birou, lumină de seară', tag: 'Produs pe suprafață', g: 'linear-gradient(135deg,#e7239c55,#23e76e33)' },
  { title: 'Vlog de festival, culise', tag: 'Logo pe haine', g: 'linear-gradient(135deg,#8e2de255,#e7239c33)' },
  { title: 'Roadtrip, oprire în oraș', tag: 'Panou / vitrină', g: 'linear-gradient(135deg,#0ea5e955,#23e76e33)' },
  { title: 'Unboxing rapid în bucătărie', tag: 'Produs în mână', g: 'linear-gradient(135deg,#f59e0b55,#e7239c33)' },
];

const PAST = [
  { brand: 'OPPO', what: 'Telefon pe birou · 3 clipuri', status: 'Publicat', safety: 'Brand-safe' },
  { brand: 'Beach, Please! Festival', what: 'Brățară & logo pe tricou · 2 clipuri', status: 'Publicat', safety: 'Brand-safe' },
  { brand: 'Coca-Cola', what: 'Sticlă în mână · 1 clip', status: 'În aprobare', safety: 'Audit în curs' },
];

const ProfileForm: React.FC<{ user: SessionUser; onSave: (p: Partial<SessionUser>) => Promise<void> }> = ({ user, onSave }) => {
  const [form, setForm] = useState({ name: user.name, company: user.company ?? '', handle: user.handle ?? '', zone: user.zone ?? 'RO', niche: user.niche ?? '', bio: user.bio ?? '' });
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => { if (!saved) return; const t = setTimeout(() => setSaved(false), 2500); return () => clearTimeout(t); }, [saved]);

  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setForm(f => ({ ...f, [k]: e.target.value }));
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (form.name.trim().length < 2) { setError('Completează numele afișat (minim 2 caractere).'); return; }
    setError('');
    const handle = form.handle.trim();
    try {
      await onSave({ ...form, name: form.name.trim(), handle: handle && !handle.startsWith('@') ? '@' + handle : handle });
      setSaved(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Nu am putut salva profilul.');
    }
  };

  return (
    <form onSubmit={submit} noValidate className="card p-5 sm:p-6 flex flex-col gap-4" aria-labelledby="pf-title">
      <h2 id="pf-title" className="text-lg font-bold">Editează profilul</h2>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5 sm:col-span-2">
          <label htmlFor="pf-name" className="text-sm font-medium">Nume complet / nume afișat</label>
          <input id="pf-name" className="input" value={form.name} onChange={set('name')} aria-invalid={Boolean(error)} aria-describedby={error ? 'pf-name-err' : undefined} />
          {error && <p id="pf-name-err" role="alert" className="text-xs text-[#ff7ac6]">{error}</p>}
        </div>
        {user.role === 'brand' && (
          <div className="flex flex-col gap-1.5 sm:col-span-2">
            <label htmlFor="pf-company" className="text-sm font-medium">Companie / brand / festival</label>
            <input id="pf-company" className="input" value={form.company} onChange={set('company')} />
          </div>
        )}
        <div className="flex flex-col gap-1.5">
          <label htmlFor="pf-handle" className="text-sm font-medium">Handle</label>
          <input id="pf-handle" className="input" placeholder="@numele.tau" value={form.handle} onChange={set('handle')} />
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="pf-zone" className="text-sm font-medium">Zonă de activare</label>
          <select id="pf-zone" className="input" value={form.zone} onChange={set('zone')}>
            {ZONES.map(z => <option key={z} value={z} className="bg-[#0d0d14]">{z}</option>)}
          </select>
        </div>
        <div className="flex flex-col gap-1.5 sm:col-span-2">
          <label htmlFor="pf-niche" className="text-sm font-medium">Nișă principală</label>
          <input id="pf-niche" className="input" placeholder="ex. Tech & Muzică, Lifestyle, Festivaluri" value={form.niche} onChange={set('niche')} />
        </div>
        <div className="flex flex-col gap-1.5 sm:col-span-2">
          <label htmlFor="pf-bio" className="text-sm font-medium">Descriere scurtă</label>
          <textarea id="pf-bio" rows={3} className="input resize-y" value={form.bio} onChange={set('bio')} />
        </div>
      </div>
      <div className="flex items-center gap-3 flex-wrap">
        <button type="submit" className="btn btn-primary">Salvează profilul</button>
        <AnimatePresence>
          {saved && <motion.p initial={{ opacity: 0, x: -6 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }} role="status" className="text-sm text-[var(--green)]">Profilul a fost actualizat.</motion.p>}
        </AnimatePresence>
      </div>
    </form>
  );
};

export const ProfilePage: React.FC = () => {
  const { session, logout, updateProfile } = useAuth();
  const user = session?.user;

  if (!user) {
    return (
      <PageShell>
        <section className="container-x pt-32 pb-24">
          <div className="card max-w-lg mx-auto p-8 text-center flex flex-col items-center gap-4">
            <LogIn className="h-10 w-10 text-[var(--pink)]" aria-hidden="true" />
            <h1 className="text-2xl font-bold">Nu ești autentificat</h1>
            <p className="text-[var(--muted)]">Intră în cont sau creează unul ca să-ți vezi profilul, portofoliul și plasările AI.</p>
            <div className="flex gap-2 flex-wrap justify-center">
              <Link to="/login" state={{ from: { pathname: '/profil', search: '', hash: '' } }} className="btn btn-primary">Autentifică-te <ArrowRight className="h-4 w-4" aria-hidden="true" /></Link>
              <Link to="/login?mod=cont" className="btn btn-ghost">Creează cont</Link>
            </div>
          </div>
        </section>
      </PageShell>
    );
  }

  const brand = user.role === 'brand';
  const display = brand ? user.company || user.name : user.name;
  const stats = brand
    ? [{ v: '3', l: 'Campanii active' }, { v: '12', l: 'Creatori' }, { v: '38', l: 'Plasări AI', a: true }]
    : [{ v: '25K', l: 'Audiență' }, { v: '6.8%', l: 'Engagement', a: true }, { v: '14', l: 'Plasări AI' }];

  return (
    <PageShell>
      <MotionConfig reducedMotion="user">
        <section className="container-x pt-28 pb-20 flex flex-col gap-8">
          <header className="flex flex-col gap-2">
            <p className="eyebrow">Profilul tău</p>
            <h1 className="text-3xl sm:text-4xl font-black tracking-tight">Salut, <span className="grad-text">{user.role === 'brand' ? user.company || user.name : user.name.split(' ')[0]}</span></h1>
          </header>

          <div className="grid gap-6 lg:grid-cols-[minmax(0,380px)_1fr] items-start">
            {/* Profile card */}
            <motion.article initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.45, ease: [0.22, 1, 0.36, 1] }} className="card p-6 flex flex-col gap-5 lg:sticky lg:top-24">
              <div className="flex items-center gap-4">
                <Avatar initials={initialsOf(display)} gradient="var(--grad)" round={!brand} size="h-16 w-16 text-xl" />
                <div className="min-w-0">
                  <h2 className="text-xl font-bold flex items-center gap-1.5"><span className="truncate">{display}</span><BadgeCheck className="h-4 w-4 shrink-0 text-[var(--green)]" aria-label="Verificat" /></h2>
                  <p className="text-sm text-[var(--muted)] flex items-center gap-1 truncate">{user.handle}{user.zone && <> · <MapPin className="h-3 w-3" aria-hidden="true" />{user.zone}</>}</p>
                  <span className="chip mt-2 !text-[var(--pink)]">{brand ? 'Firmă / Brand' : 'Creator'}</span>
                </div>
              </div>
              {user.bio && <p className="text-sm text-[var(--muted)] leading-relaxed">{user.bio}</p>}
              <div className="grid grid-cols-3 gap-2">{stats.map(s => <Stat key={s.l} value={s.v} label={s.l} accent={s.a} />)}</div>
              {user.niche && <div className="flex flex-wrap gap-1.5"><span className="chip">{user.niche}</span>{user.email && <span className="chip">{user.email}</span>}</div>}
              <div className="flex flex-col gap-2">
                <Link to={brand ? '/descopera/creatori' : '/descopera/branduri'} className="btn btn-primary">
                  {brand ? 'Descoperă creatori' : 'Descoperă branduri'} <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </Link>
                <Link to="/studio" className="btn btn-ghost"><Wand2 className="h-4 w-4" aria-hidden="true" /> Deschide Studio</Link>
                <button type="button" onClick={logout} className="btn btn-ghost text-[var(--muted)]"><LogOut className="h-4 w-4" aria-hidden="true" /> Deconectare</button>
              </div>
            </motion.article>

            <div className="flex flex-col gap-6 min-w-0">
              {/* Recent AI placements */}
              <section aria-labelledby="ai-title" className="card p-5 sm:p-6 flex flex-col gap-4">
                <div className="flex items-center justify-between gap-3">
                  <h2 id="ai-title" className="text-lg font-bold flex items-center gap-2"><Sparkles className="h-4 w-4 text-[var(--pink)]" aria-hidden="true" /> Plasări AI recente</h2>
                  <Link to="/studio" className="text-sm text-[var(--muted)] hover:text-white inline-flex items-center gap-1">Toate în Studio <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" /></Link>
                </div>
                <Link to="/studio" className="group relative block overflow-hidden rounded-2xl border border-[var(--line)] aspect-video" aria-label="Deschide clipul demo în Studio">
                  <img src="/demo/poster.jpg" alt="Cadru din clipul cu produsul plasat de AI" className="h-full w-full object-cover transition-transform duration-700 group-hover:scale-[1.04]" loading="lazy" />
                  <span className="absolute inset-0 bg-gradient-to-t from-black/75 via-black/10 to-transparent" aria-hidden="true" />
                  <span className="absolute inset-0 grid place-items-center" aria-hidden="true">
                    <span className="h-14 w-14 grid place-items-center rounded-full glass transition-transform duration-300 group-hover:scale-110"><Play className="h-5 w-5 text-white translate-x-0.5" /></span>
                  </span>
                  <span className="absolute left-4 right-4 bottom-4 flex flex-wrap items-end justify-between gap-2">
                    <span><strong className="block">Clip demo · plasare AI</strong><small className="text-white/70">Produsul rămâne pe loc · ocluzie activă</small></span>
                    <span className="chip !bg-black/40 !text-[var(--green)]"><ShieldCheck className="h-3 w-3" aria-hidden="true" /> Brand-safe</span>
                  </span>
                </Link>
              </section>

              {/* Portfolio */}
              <section aria-labelledby="pf-port" className="flex flex-col gap-3">
                <h2 id="pf-port" className="text-lg font-bold">{brand ? 'Clipuri cu produsul tău' : 'Portofoliu'}</h2>
                <ul className="grid gap-3 grid-cols-2 lg:grid-cols-4">
                  {PORTFOLIO.map((p, i) => (
                    <motion.li key={p.title} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.05 * i }} whileHover={{ y: -4 }} className="card !rounded-2xl overflow-hidden">
                      <div className="aspect-[4/5] p-3 flex flex-col justify-end" style={{ background: p.g }}>
                        <span className="chip !bg-black/40 self-start mb-auto">{p.tag}</span>
                        <p className="text-sm font-semibold leading-snug">{p.title}</p>
                      </div>
                    </motion.li>
                  ))}
                </ul>
              </section>

              {/* Past placements */}
              <section aria-labelledby="pf-past" className="card p-5 sm:p-6 flex flex-col gap-3">
                <h2 id="pf-past" className="text-lg font-bold">Plasări anterioare</h2>
                <ul className="divide-y divide-[var(--line)]">
                  {PAST.map(p => (
                    <li key={p.brand} className="py-3 flex flex-wrap items-center justify-between gap-2">
                      <div><strong className="block text-sm">{p.brand}</strong><span className="text-sm text-[var(--muted)]">{p.what}</span></div>
                      <div className="flex gap-1.5">
                        <span className="chip">{p.status}</span>
                        <span className={`chip ${p.safety === 'Brand-safe' ? '!text-[var(--green)]' : ''}`}>{p.safety}</span>
                      </div>
                    </li>
                  ))}
                </ul>
              </section>

              <ProfileForm key={user.id} user={user} onSave={updateProfile} />
            </div>
          </div>
        </section>
      </MotionConfig>
    </PageShell>
  );
};
