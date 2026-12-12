import React, { useEffect, useRef, useState } from 'react';
import { Link, NavLink, useLocation } from 'react-router-dom';
import { AnimatePresence, motion } from 'framer-motion';
import { ChevronDown, Menu, MessageCircle, Sparkles, X, Building2, Users } from 'lucide-react';
import { SeamlyLogo } from './SeamlyLogo';
import { useAuth } from '../context/AuthContext';
import { useNotifications } from '../lib/notifications';

const links = [
  { to: '/#cum', label: 'Cum funcționează', match: (p: string, h: string) => p === '/' && h === '#cum' },
  { to: '/studio', label: 'Studio', match: (p: string) => p.startsWith('/studio') },
  { to: '/agent', label: 'Agent AI', match: (p: string) => p.startsWith('/agent'), icon: true },
];
const discover = [
  { to: '/descopera/branduri', label: 'Branduri & festivaluri', desc: 'Campanii care caută creatori', Icon: Building2 },
  { to: '/descopera/creatori', label: 'Creatori', desc: 'Profiluri verificate, audiențe reale', Icon: Users },
];

const pill = 'relative inline-flex items-center gap-1.5 min-h-[44px] px-3.5 rounded-full text-sm font-medium transition-colors duration-200';

// Real SVG refraction in backdrop-filter only renders in Chromium; others keep the plain blur.
const useLiquid = () =>
  useEffect(() => {
    const brands = (navigator as Navigator & { userAgentData?: { brands?: { brand: string }[] } }).userAgentData?.brands;
    if (brands?.some((b) => b.brand === 'Chromium')) document.documentElement.classList.add('liquid');
  }, []);

export const Navbar: React.FC = () => {
  const { pathname, hash } = useLocation();
  const { session, logout } = useAuth();
  const me = session?.user;
  const { unread } = useNotifications();
  const [scrolled, setScrolled] = useState(false);
  const [open, setOpen] = useState(false);
  const [discOpen, setDiscOpen] = useState(false);
  const discRef = useRef<HTMLLIElement>(null);
  useLiquid();

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 24);
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  // Close menus on navigation
  useEffect(() => { setOpen(false); setDiscOpen(false); }, [pathname, hash]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { setOpen(false); setDiscOpen(false); } };
    const onDown = (e: PointerEvent) => { if (!discRef.current?.contains(e.target as Node)) setDiscOpen(false); };
    window.addEventListener('keydown', onKey);
    window.addEventListener('pointerdown', onDown);
    return () => { window.removeEventListener('keydown', onKey); window.removeEventListener('pointerdown', onDown); };
  }, []);

  useEffect(() => {
    document.body.style.overflow = open ? 'hidden' : '';
    return () => { document.body.style.overflow = ''; };
  }, [open]);

  const discActive = pathname.startsWith('/descopera');

  return (
    <header className="fixed inset-x-0 top-3 sm:top-4 z-50 flex justify-center px-3 sm:px-4 pointer-events-none">
      <svg width="0" height="0" className="absolute" aria-hidden="true">
        <filter id="liquid" x="0%" y="0%" width="100%" height="100%" colorInterpolationFilters="sRGB">
          <feTurbulence type="fractalNoise" baseFrequency="0.008 0.013" numOctaves={2} seed={11} result="noise" />
          <feGaussianBlur in="noise" stdDeviation="3" result="map" />
          <feDisplacementMap in="SourceGraphic" in2="map" scale={48} xChannelSelector="R" yChannelSelector="G" />
        </filter>
      </svg>
      <a href="#continut" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-16 btn btn-primary pointer-events-auto">Sari la conținut</a>

      <nav
        aria-label="Navigare principală"
        className={`glass-hi glass-liquid pointer-events-auto flex items-center gap-3 rounded-full py-1.5 pl-4 pr-1.5 transition-[width,background-color,box-shadow] duration-700 ease-[cubic-bezier(.22,1,.36,1)] ${
          scrolled ? 'w-[min(1060px,100%)] !bg-[rgba(12,12,18,.55)]' : 'w-[min(1160px,100%)]'
        }`}
      >
        <Link to="/" aria-label="Seamly, pagina principală" className="group inline-flex min-h-[44px] items-center rounded-full pr-2">
          <SeamlyLogo />
        </Link>

        <ul className="ml-auto hidden lg:flex items-center gap-0.5">
          {links.map((l) => {
            const active = l.match(pathname, hash);
            return (
              <li key={l.to}>
                <Link to={l.to} aria-current={active ? 'page' : undefined} className={`${pill} ${active ? 'text-[var(--ink)]' : 'text-[var(--muted)] hover:text-[var(--ink)] hover:bg-white/[.06]'}`}>
                  {active && <motion.span layoutId="nav-active" className="absolute inset-0 rounded-full bg-white/10 border border-white/10" transition={{ type: 'spring', stiffness: 400, damping: 34 }} />}
                  {l.icon && <Sparkles className="relative w-3.5 h-3.5 text-[var(--green)]" aria-hidden="true" />}
                  <span className="relative">{l.label}</span>
                </Link>
              </li>
            );
          })}
          <li ref={discRef} className="relative" onMouseEnter={() => setDiscOpen(true)} onMouseLeave={() => setDiscOpen(false)}>
            <button
              type="button"
              aria-expanded={discOpen}
              aria-controls="nav-descopera"
              onClick={() => setDiscOpen((v) => !v)}
              className={`${pill} ${discActive ? 'text-[var(--ink)]' : 'text-[var(--muted)] hover:text-[var(--ink)] hover:bg-white/[.06]'}`}
            >
              {discActive && <motion.span layoutId="nav-active" className="absolute inset-0 rounded-full bg-white/10 border border-white/10" transition={{ type: 'spring', stiffness: 400, damping: 34 }} />}
              <span className="relative">Descoperă</span>
              <ChevronDown className={`relative w-4 h-4 transition-transform duration-300 ${discOpen ? 'rotate-180' : ''}`} aria-hidden="true" />
            </button>
            <AnimatePresence>
              {discOpen && (
                <motion.div
                  id="nav-descopera"
                  initial={{ opacity: 0, y: 8, scale: 0.98 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: 6, scale: 0.98 }}
                  transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
                  className="absolute right-0 top-full pt-2 w-72"
                >
                  <ul className="rounded-3xl border border-[var(--line)] bg-[rgba(14,14,22,.92)] backdrop-blur-xl p-2 shadow-[0_30px_60px_-20px_rgba(0,0,0,.8)]">
                    {discover.map(({ to, label, desc, Icon }) => (
                      <li key={to}>
                        <NavLink to={to} className={({ isActive }) => `flex items-start gap-3 rounded-2xl p-3 min-h-[44px] transition-colors hover:bg-white/[.06] ${isActive ? 'bg-white/[.06]' : ''}`}>
                          <span className="grid place-items-center w-9 h-9 shrink-0 rounded-xl bg-white/5 border border-[var(--line)] text-[var(--pink)]"><Icon className="w-4 h-4" aria-hidden="true" /></span>
                          <span><span className="block text-sm font-semibold text-[var(--ink)]">{label}</span><span className="block text-xs text-[var(--muted)]">{desc}</span></span>
                        </NavLink>
                      </li>
                    ))}
                  </ul>
                </motion.div>
              )}
            </AnimatePresence>
          </li>
        </ul>

        <div className="ml-auto lg:ml-2 flex items-center gap-1.5">
          {me ? (
            <>
              <Link to="/mesaje" aria-label={unread ? `Mesaje, ${unread} necitite` : 'Mesaje'} aria-current={pathname.startsWith('/mesaje') ? 'page' : undefined}
                className={`${pill} text-[var(--muted)] hover:text-[var(--ink)] hover:bg-white/[.06]`}>
                <MessageCircle className="h-4 w-4" aria-hidden="true" /><span className="hidden xl:inline">Mesaje</span>
                {unread > 0 && <span aria-hidden="true" className="absolute top-1.5 right-1.5 min-w-[18px] h-[18px] px-1 rounded-full bg-[var(--pink)] text-white text-[0.65rem] font-bold grid place-items-center">{unread > 9 ? '9+' : unread}</span>}
              </Link>
              <button type="button" onClick={logout} className={`${pill.replace('inline-flex', 'hidden sm:inline-flex')} whitespace-nowrap text-[var(--muted)] hover:text-[var(--ink)] hover:bg-white/[.06]`}>Ieși din cont</button>
              <Link to="/profil" className="btn btn-primary btn-shine !min-h-[42px] !px-4 sm:!px-5 text-sm whitespace-nowrap max-w-[6.5rem] sm:max-w-[14rem]"><span className="truncate">{me.role === 'brand' ? me.company || me.name : me.name}</span></Link>
            </>
          ) : (
            <>
              <Link to="/login" className={`${pill.replace('inline-flex', 'hidden sm:inline-flex')} whitespace-nowrap text-[var(--muted)] hover:text-[var(--ink)] hover:bg-white/[.06]`}>Intră în cont</Link>
              <Link to="/login?mod=cont" className="btn btn-primary btn-shine !min-h-[42px] !px-4 sm:!px-5 text-sm whitespace-nowrap">Începe gratuit</Link>
            </>
          )}
          <button
            type="button"
            className="lg:hidden grid place-items-center w-11 h-11 rounded-full text-[var(--ink)] hover:bg-white/[.08]"
            aria-expanded={open}
            aria-controls="nav-mobil"
            aria-label={open ? 'Închide meniul' : 'Deschide meniul'}
            onClick={() => setOpen((v) => !v)}
          >
            {open ? <X className="w-5 h-5" aria-hidden="true" /> : <Menu className="w-5 h-5" aria-hidden="true" />}
          </button>
        </div>
      </nav>

      <AnimatePresence>
        {open && (
          <>
            <motion.div
              key="scrim"
              className="fixed inset-0 -z-10 bg-black/60 backdrop-blur-sm pointer-events-auto lg:hidden"
              initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
              onClick={() => setOpen(false)}
              aria-hidden="true"
            />
            <motion.div
              key="sheet"
              id="nav-mobil"
              initial={{ opacity: 0, y: -12, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -8, scale: 0.98 }}
              transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
              className="lg:hidden pointer-events-auto absolute top-[68px] inset-x-3 sm:inset-x-4 rounded-[28px] border border-[var(--line)] bg-[rgba(12,12,18,.94)] backdrop-blur-2xl p-3 shadow-[0_40px_80px_-20px_rgba(0,0,0,.9)] max-h-[calc(100svh-90px)] overflow-y-auto"
            >
              <ul className="flex flex-col">
                {[...links, ...discover.map((d) => ({ to: d.to, label: `Descoperă ${d.label.toLowerCase()}`, match: (p: string) => p === d.to, icon: false }))].map((l, i) => (
                  <motion.li key={l.to} initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0.04 * i + 0.05 }}>
                    <Link to={l.to} aria-current={l.match(pathname, hash) ? 'page' : undefined} className={`flex items-center gap-2 min-h-[52px] px-4 rounded-2xl text-base font-medium hover:bg-white/[.06] ${l.match(pathname, hash) ? 'bg-white/[.07] text-[var(--ink)]' : 'text-[#d4d4d8]'}`}>
                      {l.icon && <Sparkles className="w-4 h-4 text-[var(--green)]" aria-hidden="true" />}
                      {l.label}
                    </Link>
                  </motion.li>
                ))}
              </ul>
              <div className="mt-2 grid grid-cols-2 gap-2 border-t border-[var(--line)] pt-3">
                {me ? (
                  <>
                    <button type="button" onClick={logout} className="btn btn-ghost">Ieși din cont</button>
                    <Link to="/profil" className="btn btn-primary btn-shine">Profilul meu</Link>
                  </>
                ) : (
                  <>
                    <Link to="/login" className="btn btn-ghost">Intră în cont</Link>
                    <Link to="/login?mod=cont" className="btn btn-primary btn-shine">Începe gratuit</Link>
                  </>
                )}
              </div>
            </motion.div>
          </>
        )}
      </AnimatePresence>
    </header>
  );
};
