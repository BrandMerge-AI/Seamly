import React, { useState } from 'react';
import { useLocation, useNavigate, useSearchParams, type Location } from 'react-router-dom';
import { AnimatePresence, MotionConfig, motion } from 'framer-motion';
import { ArrowRight, Building2, Loader2, Lock, Mail, ShieldCheck, Sparkles, Target, User, Wand2 } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { Field, PasswordField, RoleSwitch } from '../components/auth/AuthFields';
import { validateAuth, type AuthMode, type AuthValues, type FieldErrors } from '../components/auth/authSchema';
import { AuthError, useAuth } from '../context/AuthContext';
import type { UserRole } from '../types/agent';

const COPY = {
  creator: {
    kicker: 'Pentru creatori de conținut',
    h1a: 'Clipurile tale,',
    h1b: 'sponsorizate fără refilmare.',
    lead: 'Primești campanii potrivite nișei tale, iar AI-ul Seamly inserează produsul direct în clipurile deja filmate.',
    benefits: [
      { icon: Target, t: 'Campanii potrivite nișei tale', d: 'Propuneri de la branduri și festivaluri adaptate audienței tale.' },
      { icon: ShieldCheck, t: 'Audit de brand-safety', d: 'Verificăm marcajele și contextul înainte să publici, ca să nu refaci nimic.' },
      { icon: Wand2, t: 'Produsul stă pe loc', d: 'Urmărire cadru cu cadru și ocluzie corectă când treci prin fața lui.' },
    ],
    proof: ['Plasare aprobată', 'Coca-Cola pe plajă', 'Potrivire 94% · acum 2 min'],
    loginTitle: 'Bine ai revenit',
    contTitle: 'Creează cont de creator',
    loginSub: 'Intră în contul de creator ca să-ți vezi campaniile și plasările AI.',
    contSub: 'Completează datele de bază pentru profilul tău de creator.',
    nameLabel: 'Nume complet sau nume afișat',
    emailLabel: 'Adresă de email',
    loginSubmit: 'Intră în cont',
    contSubmit: 'Creează profilul de creator',
  },
  brand: {
    kicker: 'Pentru branduri, agenții & festivaluri',
    h1a: 'Produsul tău,',
    h1b: 'în clipuri deja filmate.',
    lead: 'Descoperă creatori verificați pe piețele țintă și lasă AI-ul să plaseze produsul natural, cu audit de conformitate inclus.',
    benefits: [
      { icon: Target, t: 'Creatori verificați pe zone și nișe', d: 'Filtrează după țară, audiență și engagement real.' },
      { icon: ShieldCheck, t: 'Audit AI de conformitate', d: 'Marcaje #ad, mențiuni și cerințe din brief verificate automat.' },
      { icon: Wand2, t: 'Fără editor, fără refilmare', d: 'Încarci produsul, alegi clipul, Studio face restul.' },
    ],
    proof: ['Campanie activă', '12 creatori', 'Beach, Please! · 38 plasări AI'],
    loginTitle: 'Autentificare firmă / brand',
    contTitle: 'Creează cont de firmă / brand',
    loginSub: 'Intră în contul brandului pentru a descoperi creatori și a lansa plasări.',
    contSub: 'Configurează profilul brandului sau festivalului tău.',
    nameLabel: 'Numele tău în echipă',
    emailLabel: 'Email de companie / brand',
    loginSubmit: 'Intră și deschide Studio',
    contSubmit: 'Creează contul de brand',
  },
} as const;

const EMPTY: AuthValues = { name: '', company: '', email: '', password: '', terms: false };

export const LoginPage: React.FC = () => {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const { login, signup } = useAuth();

  const mode: AuthMode = params.get('mod') === 'cont' ? 'cont' : 'login';
  const role: UserRole = ['brand', 'firma'].includes(params.get('rol') ?? '') ? 'brand' : 'creator';
  const c = COPY[role];

  const [values, setValues] = useState<AuthValues>(EMPTY);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [touched, setTouched] = useState(false);
  const [pending, setPending] = useState(false);
  const [status, setStatus] = useState('');
  const [formError, setFormError] = useState('');

  // Keep `state.from` (set by ProtectedAgentRoute) when switching tab/role via the URL.
  const setParam = (key: 'mod' | 'rol', value: string) => {
    const next = new URLSearchParams(params);
    next.set(key, value);
    setParams(next, { replace: true, state: location.state });
    setErrors({});
    setTouched(false);
    setStatus('');
    setFormError('');
  };

  const update = <K extends keyof AuthValues>(key: K, v: AuthValues[K]) => {
    const next = { ...values, [key]: v };
    setValues(next);
    if (touched) setErrors(validateAuth(mode, role === 'brand', next));
  };

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (pending) return;
    setTouched(true);
    const errs = validateAuth(mode, role === 'brand', values);
    setErrors(errs);
    if (Object.keys(errs).length) {
      setStatus('');
      document.getElementById(`auth-${Object.keys(errs)[0]}`)?.focus();
      return;
    }
    setPending(true);
    setFormError('');
    setStatus(mode === 'cont' ? 'Îți creăm profilul…' : 'Te autentificăm…');
    let user;
    try {
      user = await (mode === 'cont' ? signup : login)({ role, email: values.email, password: values.password, name: values.name, company: values.company });
    } catch (err) {
      setPending(false);
      setStatus('');
      setFormError(err instanceof AuthError ? err.message : 'Ceva n-a mers. Încearcă din nou.');
      return;
    }
    setStatus(mode === 'cont' ? 'Profilul a fost creat! Te redirecționăm…' : 'Autentificare reușită! Te redirecționăm…');
    const from = (location.state as { from?: Location } | null)?.from;
    navigate(from ? from.pathname + from.search + from.hash : user.role === 'brand' ? '/studio' : '/profil', { replace: true });
  };

  return (
    <PageShell footer={false}>
      <MotionConfig reducedMotion="user">
        <div className="container-x pt-28 pb-16 grid gap-10 lg:grid-cols-[1.05fr_1fr] lg:items-center">
          {/* Left: role pitch */}
          <section aria-label="Despre contul ales" className="flex flex-col gap-6 order-2 lg:order-1">
            <AnimatePresence mode="wait">
              <motion.div key={role} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} transition={{ duration: 0.3 }} className="flex flex-col gap-5">
                <p className="eyebrow">{c.kicker}</p>
                <h1 className="text-3xl sm:text-5xl font-black tracking-tight leading-[1.05]">
                  {c.h1a} <span className="grad-text">{c.h1b}</span>
                </h1>
                <p className="text-[var(--muted)] text-base sm:text-lg max-w-xl">{c.lead}</p>
                <ul className="flex flex-col gap-3">
                  {c.benefits.map((b, i) => (
                    <li key={b.t} className="flex gap-3">
                      <span className="h-10 w-10 shrink-0 grid place-items-center rounded-xl border border-[var(--line)] bg-white/[.04]" aria-hidden="true">
                        <b.icon className={`h-4 w-4 ${i === 1 ? 'text-[var(--green)]' : 'text-[var(--pink)]'}`} />
                      </span>
                      <div><strong className="block text-sm">{b.t}</strong><span className="text-sm text-[var(--muted)]">{b.d}</span></div>
                    </li>
                  ))}
                </ul>
                <div className="glass rounded-2xl p-4 flex items-center gap-3 max-w-sm" aria-hidden="true">
                  <span className="h-10 w-10 grid place-items-center rounded-xl" style={{ background: 'var(--grad)' }}><Sparkles className="h-4 w-4 text-white" /></span>
                  <div className="flex flex-col"><small className="text-xs text-[var(--muted)]">{c.proof[0]}</small><strong>{c.proof[1]}</strong><small className="text-xs text-[var(--dim)]">{c.proof[2]}</small></div>
                </div>
              </motion.div>
            </AnimatePresence>
          </section>

          {/* Right: form */}
          <section aria-labelledby="auth-title" className="glass rounded-[var(--radius)] p-5 sm:p-8 flex flex-col gap-5 order-1 lg:order-2 shadow-[0_40px_120px_-40px_color-mix(in_srgb,var(--pink)_40%,transparent)]">
            <div role="tablist" aria-label="Autentificare sau cont nou" className="flex gap-1 border-b border-[var(--line)]">
              {(['login', 'cont'] as const).map(m => (
                <button
                  key={m}
                  type="button"
                  role="tab"
                  id={`tab-${m}`}
                  aria-selected={mode === m}
                  aria-controls="auth-panel"
                  onClick={() => setParam('mod', m)}
                  className={`relative min-h-[44px] px-4 text-sm font-semibold transition-colors ${mode === m ? 'text-white' : 'text-[var(--muted)] hover:text-white'}`}
                >
                  {m === 'login' ? 'Autentificare' : 'Creează cont'}
                  {mode === m && <motion.span layoutId="tab-line" className="absolute left-2 right-2 -bottom-px h-0.5 rounded-full" style={{ background: 'var(--grad)' }} />}
                </button>
              ))}
            </div>

            <div id="auth-panel" role="tabpanel" aria-labelledby={`tab-${mode}`} className="flex flex-col gap-5">
              <RoleSwitch role={role} onChange={r => setParam('rol', r)} />
              <div>
                <h2 id="auth-title" className="text-2xl font-bold">{mode === 'cont' ? c.contTitle : c.loginTitle}</h2>
                <p className="text-sm text-[var(--muted)] mt-1">{mode === 'cont' ? c.contSub : c.loginSub}</p>
              </div>

              <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4">
                <AnimatePresence initial={false}>
                  {mode === 'cont' && (
                    <motion.div key="name" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} exit={{ opacity: 0, height: 0 }} className="overflow-hidden -m-1 p-1">
                      <Field id="auth-name" label={c.nameLabel} icon={<User />} autoComplete="name" placeholder="ex. Andrei Popescu" value={values.name} onChange={e => update('name', e.target.value)} error={errors.name} />
                    </motion.div>
                  )}
                  {mode === 'cont' && role === 'brand' && (
                    <motion.div key="company" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} exit={{ opacity: 0, height: 0 }} className="overflow-hidden -m-1 p-1">
                      <Field id="auth-company" label="Nume companie / brand / festival" icon={<Building2 />} autoComplete="organization" placeholder="ex. Beach, Please! Festival" value={values.company} onChange={e => update('company', e.target.value)} error={errors.company} />
                    </motion.div>
                  )}
                </AnimatePresence>

                <Field id="auth-email" label={c.emailLabel} icon={<Mail />} type="email" inputMode="email" autoComplete="username" placeholder="nume@exemplu.ro" value={values.email} onChange={e => update('email', e.target.value)} error={errors.email} />

                <PasswordField
                  id="auth-password"
                  label="Parolă"
                  icon={<Lock />}
                  autoComplete={mode === 'cont' ? 'new-password' : 'current-password'}
                  placeholder={mode === 'cont' ? 'Alege o parolă' : 'Parola ta'}
                  value={values.password}
                  onChange={e => update('password', e.target.value)}
                  error={errors.password}
                  showRules={mode === 'cont'}
                  aside={mode === 'login' && (
                    <button type="button" className="text-xs text-[var(--muted)] hover:text-white underline-offset-4 hover:underline" onClick={() => setStatus('Resetarea parolei se activează după conectarea la server.')}>
                      Ai uitat parola?
                    </button>
                  )}
                />

                {mode === 'login' ? (
                  <label className="flex items-center gap-2 text-sm text-[var(--muted)] cursor-pointer min-h-[32px]">
                    <input type="checkbox" className="h-4 w-4 accent-[var(--pink)]" /> Ține-mă minte pe acest dispozitiv
                  </label>
                ) : (
                  <div className="flex flex-col gap-1">
                    <label className="flex items-start gap-2 text-sm text-[var(--muted)] cursor-pointer">
                      <input id="auth-terms" type="checkbox" className="h-4 w-4 mt-0.5 accent-[var(--pink)]" checked={values.terms} onChange={e => update('terms', e.target.checked)} aria-invalid={Boolean(errors.terms)} aria-describedby={errors.terms ? 'auth-terms-err' : undefined} />
                      <span>Sunt de acord cu Termenii și condițiile și cu Politica de confidențialitate Seamly.</span>
                    </label>
                    {errors.terms && <p id="auth-terms-err" role="alert" className="text-xs text-[#ff7ac6]">{errors.terms}</p>}
                  </div>
                )}

                <button type="submit" className="btn btn-primary w-full disabled:opacity-70" disabled={pending} aria-busy={pending}>
                  {pending ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : null}
                  {mode === 'cont' ? c.contSubmit : c.loginSubmit}
                  {!pending && <ArrowRight className="h-4 w-4" aria-hidden="true" />}
                </button>
                {formError && <p role="alert" className="rounded-xl border border-[#ff7ac6]/40 bg-[#ff7ac6]/10 px-3 py-2 text-sm text-[#ff9fd5]">{formError}</p>}
                <p role="status" aria-live="polite" className={`text-sm text-center min-h-[1.25rem] ${status ? 'text-[var(--green)]' : ''}`}>{status}</p>
              </form>

              <p className="text-sm text-center text-[var(--muted)]">
                {mode === 'cont' ? 'Ai deja cont?' : role === 'creator' ? 'Nu ai cont de creator?' : 'Nu ai cont de firmă?'}{' '}
                <button type="button" className="font-semibold text-white underline-offset-4 hover:underline" onClick={() => setParam('mod', mode === 'cont' ? 'login' : 'cont')}>
                  {mode === 'cont' ? 'Autentifică-te' : 'Creează unul gratuit'}
                </button>
              </p>
              <p className="text-xs text-center text-[var(--dim)]">Conturi demo, parola <span className="font-mono">seamly123</span>: <span className="font-mono">brand@beachplease.demo</span> (Beach, Please!), <span className="font-mono">elena@creator.demo</span> (creator).</p>
            </div>
          </section>
        </div>
      </MotionConfig>
    </PageShell>
  );
};
