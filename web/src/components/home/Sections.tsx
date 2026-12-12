import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AnimatePresence, animate, motion } from 'framer-motion';
import { ArrowLeft, ArrowRight, BarChart3, Check, Clapperboard, Eye, Layers, MessageSquare, Plus, ShieldCheck, Sparkles, Wand2 } from 'lucide-react';
import { ChainMark } from '../SeamlyLogo';
import { Reveal, SectionHead, ease, useRevealed } from './Reveal';

/* ---------- Marquee ---------- */
const ticker = [
  'Produsul sponsorului, integrat direct în clipul deja filmat',
  'Analiză de scenă cu AI, cadru cu cadru',
  'Brand safety verificat înainte de orice plasare',
  'Ocluzie reală: oamenii trec prin fața produsului',
  'Fără editor, fără refilmări',
  'Comunicare directă între branduri și creatori',
];

export const Marquee: React.FC = () => (
  <section aria-label="Pe scurt despre Seamly" className="marquee relative z-10 overflow-hidden border-y border-[var(--line)] bg-white/[.02] py-5">
    <div className="marquee-track">
      {[0, 1].map((k) => (
        <ul key={k} className="flex" aria-hidden={k === 1 || undefined}>
          {ticker.map((t) => (
            <li key={t} className="flex items-center gap-8 whitespace-nowrap pr-8 text-[15px] font-medium text-[#d4d4d8]">
              {t}<b className="h-2 w-2 rotate-45 bg-[image:var(--grad)]" aria-hidden="true" />
            </li>
          ))}
        </ul>
      ))}
    </div>
  </section>
);

/* ---------- Cum funcționează ---------- */
const stepItems = [
  { n: '01', t: 'Brief & clip', d: 'Brandul descrie campania (Agentul AI te ajută cu brief-ul), creatorul încarcă un clip deja filmat și alegeți publicul.' },
  { n: '02', t: 'Analiză AI', d: 'Un model de viziune parcurge scenele, verifică brand safety și găsește locul potrivit: un pervaz, o masă, un raft.' },
  { n: '03', t: 'Integrare & QA', d: 'Produsul real e compus în cadru: stă fix, se ascunde după oameni, preia lumina. Apoi control de calitate automat.' },
];

export const Steps: React.FC = () => {
  const [ref, inView] = useRevealed<HTMLOListElement>();
  return (
    <section id="cum" aria-labelledby="cum-title" className="container-x scroll-mt-28 py-24 sm:py-32">
      <SectionHead id="cum-title" kicker="Cum funcționează" title={<>Trei pași. <span className="grad-text">Zero fricțiuni.</span></>}>
        Fiecare colaborare urmează același drum clar, de la brief la clip sponsorizat gata de publicat. Fără editor, fără refilmări.
      </SectionHead>
      <div className="relative">
        <motion.span
          aria-hidden="true"
          className="seam-line absolute left-[4%] right-[4%] top-[27px] hidden h-0.5 origin-left md:block"
          initial={{ scaleX: 0 }}
          animate={{ scaleX: inView ? 1 : 0 }}
          transition={{ duration: 1.8, ease, delay: 0.25 }}
        />
        <ol ref={ref} className="grid gap-10 md:grid-cols-3 md:gap-8">
          {stepItems.map((s, i) => (
            <Reveal as="li" key={s.n} delay={0.12 * i}>
              <span className="glass-hi mb-6 grid h-14 w-14 place-items-center rounded-full font-mono text-sm font-semibold !bg-[var(--bg)]">{s.n}</span>
              <h3 className="mb-2.5 text-[1.4rem] font-bold tracking-[-0.02em]">{s.t}</h3>
              <p className="max-w-sm text-[var(--muted)]">{s.d}</p>
            </Reveal>
          ))}
        </ol>
      </div>
    </section>
  );
};

/* ---------- Funcționalități (bento) ---------- */
const Tile: React.FC<{ className?: string; Icon: React.ElementType; green?: boolean; title: string; text: string; delay?: number; children?: React.ReactNode }> = ({
  className = '', Icon, green, title, text, delay, children,
}) => (
  <Reveal as="article" delay={delay} className={`card spot flex flex-col p-6 sm:p-7 transition-[border-color,transform] duration-500 hover:-translate-y-1 hover:border-white/20 ${className}`}>
    <span className={`mb-5 grid h-11 w-11 place-items-center rounded-2xl border border-[var(--line)] bg-white/5 ${green ? 'text-[var(--green)]' : 'text-[var(--pink)]'}`}><Icon className="h-5 w-5" aria-hidden="true" /></span>
    <h3 className="text-xl font-bold tracking-[-0.02em]">{title}</h3>
    <p className="mt-2 text-[var(--muted)]">{text}</p>
    {children && <div className="mt-6 flex-1">{children}</div>}
  </Reveal>
);

const pipeline = [
  ['Analiză scenă', '12 scene · 3 suprafețe stabile'],
  ['Brand safety', 'context sigur · fără conținut sensibil'],
  ['Spot ales', 'pieptul bluzei · 00:00–00:15'],
  ['Compoziție', 'ocluzie · umbre · blur de mișcare'],
  ['QA', 'scor 98 · gata de publicare'],
];

const Stagger: React.FC<{ children: React.ReactNode[]; className?: string; as?: 'ul' | 'div' }> = ({ children, className, as = 'ul' }) => {
  const M = motion[as] as typeof motion.div;
  const [ref, shown] = useRevealed<HTMLDivElement>();
  return (
    <M ref={ref} className={className} initial="h" animate={shown ? 's' : 'h'} variants={{ s: { transition: { staggerChildren: 0.12, delayChildren: 0.2 } } }}>
      {children}
    </M>
  );
};
const item = { h: { opacity: 0, y: 10 }, s: { opacity: 1, y: 0, transition: { duration: 0.6, ease } } };

export const Features: React.FC = () => (
  <section id="functii" aria-labelledby="functii-title" className="container-x scroll-mt-28 py-24 sm:py-32">
    <SectionHead id="functii-title" kicker="Funcționalități" title={<>Tot ce ține de o colaborare, <span className="grad-text">într-un singur loc.</span></>} />
    <div className="grid gap-4 md:grid-cols-6">
      <Tile className="md:col-span-4" Icon={Wand2} title="Plasare AI în video" text="Încarci clipul, alegi sponsorul și publicul. Pipeline-ul face restul și îți arată fiecare decizie.">
        <Stagger className="grid gap-2 font-mono text-[13px]">
          {pipeline.map(([k, v]) => (
            <motion.li key={k} variants={item} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border border-[var(--line)] bg-black/25 px-3.5 py-2.5">
              <Check className="h-4 w-4 shrink-0 text-[var(--green)]" aria-hidden="true" />
              <span className="text-[var(--ink)]">{k}</span>
              <span className="text-[var(--dim)] sm:ml-auto">{v}</span>
            </motion.li>
          ))}
        </Stagger>
      </Tile>
      <Tile className="md:col-span-2" Icon={ShieldCheck} title="Audit AI de conformitate" text="Fiecare clip e verificat automat înainte de publicare." delay={0.08}>
        <Stagger className="grid gap-2.5 text-sm">
          {['Context sigur pentru brand', 'Marcaj #ad vizibil', 'Cerințele din brief'].map((t) => (
            <motion.li key={t} variants={item} className="flex items-center gap-2.5"><span className="grid h-6 w-6 place-items-center rounded-full bg-[var(--green)]/15 text-[var(--green)]"><Check className="h-3.5 w-3.5" aria-hidden="true" /></span>{t}</motion.li>
          ))}
        </Stagger>
      </Tile>
      <Tile className="md:col-span-2" Icon={Layers} green title="Ocluzie & lumină reale" text="Produsul rămâne ancorat în scenă și se comportă ca un obiect real." delay={0.04}>
        <div className="flex flex-wrap gap-2">
          {['Stă fix în cadru', 'Trece în spatele oamenilor', 'Umbre', 'Blur de mișcare', 'Tonuri potrivite'].map((t) => <span key={t} className="tag tag-ok">{t}</span>)}
        </div>
      </Tile>
      <Tile className="md:col-span-2" Icon={MessageSquare} title="Comunicare directă" text="Brandul și creatorul vorbesc direct, în contextul brief-ului." delay={0.1}>
        <Stagger as="div" className="grid gap-2 text-sm">
          <motion.p variants={item} className="max-w-[88%] rounded-2xl rounded-bl-md bg-white/[.06] px-3.5 py-2.5"><small className="block text-xs text-[var(--muted)]">Beach, Please!</small>Putem pune brățara festivalului în clipul din backstage?</motion.p>
          <motion.p variants={item} className="ml-auto max-w-[88%] rounded-2xl rounded-br-md bg-[var(--pink)]/20 px-3.5 py-2.5"><small className="block text-xs text-[var(--muted)]">Tu</small>Da, fără refilmare. Trimit varianta azi.</motion.p>
        </Stagger>
      </Tile>
      <Tile className="md:col-span-2" Icon={BarChart3} green title="Metrici reale" text="Audiențe conectate direct din platforme, nu capturi de ecran." delay={0.16}>
        <BarsViz />
      </Tile>
    </div>
  </section>
);

const BarsViz: React.FC = () => {
  const [ref, inView] = useRevealed<HTMLDivElement>();
  return (
    <div ref={ref} className="flex h-24 items-end gap-2" aria-hidden="true">
      {[38, 56, 44, 72, 61, 88, 100].map((h, i) => (
        <motion.i key={i} className="flex-1 origin-bottom rounded-t-md bg-[linear-gradient(180deg,var(--green),color-mix(in_srgb,var(--green)_15%,transparent))]"
          style={{ height: `${h}%` }} initial={{ scaleY: 0 }} animate={{ scaleY: inView ? 1 : 0 }} transition={{ duration: 0.9, ease, delay: 0.2 + i * 0.07 }} />
      ))}
    </div>
  );
};

/* ---------- Pentru creatori / branduri ---------- */
const audiences = [
  {
    id: 'creatori', tab: 'Pentru creatori',
    title: <>Concentrează-te pe conținut. <span className="grad-text">Restul e automat.</span></>,
    benefits: [
      [Sparkles, 'Brief-uri potrivite nișei tale', 'Primești propuneri de la branduri și festivaluri adaptate audienței tale.'],
      [Clapperboard, 'Fără refilmări', 'Sponsorul e integrat în clipul tău deja filmat. Tu filmezi o dată, ca de obicei.'],
      [ShieldCheck, 'Audit fără stres', 'Verificăm marcajele și cerințele înainte să publici, ca să nu refaci nimic.'],
    ] as const,
    cta: ['Creează cont de creator', '/login?mod=cont&rol=creator'],
    card: {
      av: 'ȘM', name: 'Ștefan Munteanu', sub: '@stefan.tech · Tech & Music', pill: 'Profil conectat',
      kpis: [['42K', 'Urmăritori'], ['7.9%', 'Engagement'], ['18', 'Campanii']],
      list: 'Brief-uri potrivite',
      rows: [['BP', 'Beach, Please! Festival', 'Reel + 3 Stories', '96% potrivire', true], ['GR', 'Global Records', 'Culise lansare · TikTok', '91% potrivire', true]],
    },
  },
  {
    id: 'branduri', tab: 'Pentru branduri',
    title: <>Produsul tău, <span className="grad-text">în clipuri deja filmate.</span></>,
    benefits: [
      [Eye, 'Creatori verificați în mai multe țări', 'Micro și mid-creatori cu audiențe validate și engagement real.'],
      [Wand2, 'Plasare AI, fără editor', 'Produsul real apare în scenă, ancorat, cu ocluzie și lumină potrivite.'],
      [ShieldCheck, 'Brand safety la fiecare clip', 'Contextul și mențiunile legale sunt verificate înainte de publicare.'],
    ] as const,
    cta: ['Încearcă Studio', '/studio'],
    card: {
      av: 'BP', name: 'Beach, Please! Festival', sub: 'Campanie · Costinești · cu Selly, Global Records & Vidra Productions', pill: 'Activă',
      kpis: [['12', 'Creatori'], ['1.2M', 'Vizualizări'], ['4', 'Țări']],
      list: 'Clipuri integrate',
      rows: [['SE', 'Selly', 'Vlog culise · YouTube', 'Aprobat', true], ['EV', 'Elena Varga', 'TikTok · RO', 'În QA', false]],
    },
  },
];

export const Audience: React.FC = () => {
  const [active, setActive] = useState(0);
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  const a = audiences[active];
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    const n = (active + 1) % 2;
    setActive(n);
    tabs.current[n]?.focus();
  };
  return (
    <section id="pentru" aria-labelledby="pentru-title" className="container-x scroll-mt-28 py-24 sm:py-32">
      <SectionHead id="pentru-title" center kicker="Pentru cine e" title={<>Construit pentru <span className="grad-text">ambele părți</span> ale colaborării.</>} />
      <Reveal className="mb-12 flex justify-center">
        <div role="tablist" aria-label="Alege publicul" onKeyDown={onKey} className="glass-hi glass-liquid relative inline-flex rounded-full p-1.5">
          {audiences.map((x, i) => (
            <button
              key={x.id}
              ref={(el) => { tabs.current[i] = el; }}
              type="button" role="tab" id={`t-${x.id}`} aria-controls={`p-${x.id}`} aria-selected={i === active} tabIndex={i === active ? 0 : -1}
              onClick={() => setActive(i)}
              className={`relative min-h-[44px] rounded-full px-5 text-sm font-semibold transition-colors sm:px-6 ${i === active ? 'text-white' : 'text-[var(--muted)] hover:text-[var(--ink)]'}`}
            >
              {i === active && <motion.span layoutId="aud-pill" className="absolute inset-0 rounded-full bg-[var(--pink)] shadow-[0_8px_24px_-8px_var(--pink)]" transition={{ type: 'spring', stiffness: 380, damping: 32 }} />}
              <span className="relative">{x.tab}</span>
            </button>
          ))}
        </div>
      </Reveal>

      <AnimatePresence mode="wait">
        <motion.div
          key={a.id} id={`p-${a.id}`} role="tabpanel" aria-labelledby={`t-${a.id}`}
          initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -10 }} transition={{ duration: 0.4, ease }}
          className="grid items-center gap-10 lg:grid-cols-2 lg:gap-16"
        >
          <div>
            <h3 className="text-[clamp(1.7rem,3.2vw,2.5rem)] font-black leading-[1.08] tracking-[-0.03em]">{a.title}</h3>
            <ul className="mt-8 grid gap-5">
              {a.benefits.map(([Icon, t, d], i) => (
                <li key={t} className="flex gap-4">
                  <span className={`grid h-11 w-11 shrink-0 place-items-center rounded-2xl border border-[var(--line)] bg-white/5 ${i % 2 ? 'text-[var(--green)]' : 'text-[var(--pink)]'}`}><Icon className="h-5 w-5" aria-hidden="true" /></span>
                  <div><strong className="block">{t}</strong><span className="text-[var(--muted)]">{d}</span></div>
                </li>
              ))}
            </ul>
            <Link to={a.cta[1]} className="btn btn-primary btn-shine mt-9">{a.cta[0]} <ArrowRight className="btn-arrow h-4 w-4" aria-hidden="true" /></Link>
          </div>

          <div className="card spot glass-hi p-5 sm:p-7">
            <div className="flex flex-wrap items-center gap-3.5">
              <span className={`mono-av !h-[52px] !w-[52px] !rounded-2xl ${active ? 'alt' : ''}`}>{a.card.av}</span>
              <div className="min-w-0 flex-1"><strong className="block">{a.card.name}</strong><small className="text-[var(--muted)]">{a.card.sub}</small></div>
              <span className="tag tag-ok">{a.card.pill}</span>
            </div>
            <dl className="my-6 grid grid-cols-3 gap-2.5">
              {a.card.kpis.map(([v, l]) => (
                <div key={l} className="flex flex-col-reverse rounded-2xl border border-[var(--line)] bg-black/25 p-3 sm:p-4">
                  <dt className="text-xs text-[var(--muted)]">{l}</dt>
                  <dd className="font-mono text-lg font-semibold sm:text-xl">{v}</dd>
                </div>
              ))}
            </dl>
            <p className="eyebrow !text-[var(--dim)] mb-3">{a.card.list}</p>
            <ul className="grid gap-2">
              {a.card.rows.map(([av, n, s, v, ok], i) => (
                <li key={String(n)} className="flex items-center gap-3 rounded-2xl border border-[var(--line)] bg-white/[.03] p-2.5 pr-4">
                  <span className={`mono-av !h-[34px] !w-[34px] !rounded-[11px] !text-[11px] ${i ? 'alt' : ''}`}>{av}</span>
                  <span className="min-w-0 flex-1 text-sm"><span className="block truncate font-semibold">{n}</span><small className="text-[var(--muted)]">{s}</small></span>
                  <b className={`shrink-0 font-mono text-[13px] ${ok ? 'text-[var(--green)]' : 'text-[var(--muted)]'}`}>{v}</b>
                </li>
              ))}
            </ul>
          </div>
        </motion.div>
      </AnimatePresence>
    </section>
  );
};

/* ---------- Campanii ---------- */
const camps = [
  ['BP', 'Beach, Please! Festival', 'Mainstage Reels & culise pe plajă', ['Instagram', 'TikTok'], 'Plasare: brățară & merch', '09 Iul', 'linear-gradient(135deg,#e7239c,#ff8a00)'],
  ['CC', 'Coca-Cola', 'Refresh pe plajă, în fața scenei', ['Instagram', 'TikTok'], 'Plasare: sticlă în mână', '07 Iul', 'linear-gradient(135deg,#e41e26,#ff8a00)'],
  ['OP', 'OPPO', 'Review cameră de telefon la festival', ['TikTok', 'YouTube'], 'Plasare: birou', '02 Iul', 'linear-gradient(135deg,#23e76e,#0ea5e9)'],
  ['ES', 'Essence', 'Rutina de pregătire pentru festival', ['Instagram'], 'Plasare: raft baie', '18 Iun', 'linear-gradient(135deg,#f59e0b,#e7239c)'],
  ['GR', 'Global Records', 'Culise de lansare & sesiuni de studio', ['TikTok', 'Instagram'], 'Plasare: logo pe haine', '14 Aug', 'linear-gradient(135deg,#8e2de2,#4a00e0)'],
  ['VP', 'Vidra Productions', 'Aftermovie & cadre de pe scenă', ['YouTube', 'Instagram'], 'Plasare: ecran scenă', '05 Sep', 'linear-gradient(135deg,#00c6ff,#0072ff)'],
  ['SE', 'Selly', 'Vlog Beach, Please! din culise', ['YouTube', 'TikTok'], 'Plasare: merch festival', '20 Iul', 'linear-gradient(135deg,#ffd200,#e7239c)'],
  ['LI', 'Lidl', 'Picnic în camping, gustări pentru festival', ['YouTube', 'Instagram'], 'Plasare: masă camping', '05 Iul', 'linear-gradient(135deg,#0050aa,#ffd200)'],
  ['EM', 'eMAG', 'Unboxing gadgeturi pentru festival', ['YouTube', 'TikTok'], 'Plasare: setup', '01 Aug', 'linear-gradient(135deg,#0066ff,#e7239c)'],
] as const;

export const Campaigns: React.FC = () => {
  const rail = useRef<HTMLDivElement>(null);
  const scroll = (dir: number) => rail.current?.scrollBy({ left: dir * Math.min(rail.current.clientWidth * 0.8, 640), behavior: 'smooth' });
  return (
    <section id="campanii" aria-labelledby="campanii-title" className="scroll-mt-28 py-24 sm:py-32">
      <div className="container-x flex flex-wrap items-end justify-between gap-6">
        <SectionHead id="campanii-title" kicker="Campanii" title={<>Brief-uri gata de <span className="grad-text">plasare în video.</span></>}>
          Exemple ilustrative. Fiecare brief are deja verificat contextul de brand safety.
        </SectionHead>
        <div className="mb-12 flex gap-2 sm:mb-16">
          <button type="button" onClick={() => scroll(-1)} aria-label="Campaniile anterioare" className="btn btn-ghost !w-12 !p-0"><ArrowLeft className="h-4 w-4" aria-hidden="true" /></button>
          <button type="button" onClick={() => scroll(1)} aria-label="Campaniile următoare" className="btn btn-ghost !w-12 !p-0"><ArrowRight className="h-4 w-4" aria-hidden="true" /></button>
        </div>
      </div>
      <Reveal>
        <div
          ref={rail}
          tabIndex={0}
          role="region"
          aria-label="Exemple de campanii, derulare orizontală"
          className="no-scrollbar flex snap-x snap-mandatory gap-4 overflow-x-auto scroll-smooth px-[max(1.5rem,calc((100vw_-_1200px)/2))] scroll-px-[max(1.5rem,calc((100vw_-_1200px)/2))] pb-6"
        >
          {camps.map(([mono, brand, title, tags, spot, dl, g]) => (
            <article key={brand} className="card group flex w-[min(300px,80vw)] shrink-0 snap-start flex-col overflow-hidden transition-transform duration-500 hover:-translate-y-1.5">
              <div className="relative flex h-32 items-end overflow-hidden p-4" style={{ background: g }}>
                <span className="absolute inset-0 bg-[radial-gradient(circle_at_85%_0%,rgba(255,255,255,.4),transparent_55%)] transition-transform duration-700 group-hover:scale-140" aria-hidden="true" />
                <span className="relative grid h-11 w-11 place-items-center rounded-2xl bg-black/30 font-mono text-sm font-semibold text-white backdrop-blur">{mono}</span>
              </div>
              <div className="flex flex-1 flex-col gap-3 p-5">
                <p className="text-[13px] text-[var(--muted)]">{brand}</p>
                <h3 className="text-[1.18rem] font-bold leading-tight tracking-[-0.02em]">{title}</h3>
                <div className="flex flex-wrap gap-1.5">{tags.map((t) => <span key={t} className="tag">{t}</span>)}<span className="tag tag-ok">Brand safety ✓</span></div>
                <p className="mt-auto flex items-center justify-between gap-3 border-t border-[var(--line)] pt-3.5 text-[13px] text-[var(--muted)]">
                  <span className="font-mono text-[var(--ink)]">{spot}</span><span className="shrink-0">Deadline {dl}</span>
                </p>
              </div>
            </article>
          ))}
        </div>
      </Reveal>
    </section>
  );
};

/* ---------- Cifre ---------- */
const CountUp: React.FC<{ to: number; suffix?: string }> = ({ to, suffix = '' }) => {
  const [ref, inView] = useRevealed<HTMLSpanElement>();
  const [v, setV] = useState(to);
  useEffect(() => {
    if (!inView || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const c = animate(0, to, { duration: 1.4, ease: [0.33, 1, 0.68, 1], onUpdate: (x) => setV(Math.round(x)) });
    return () => c.stop();
  }, [inView, to]);
  return <span ref={ref}>{v}{suffix}</span>;
};

export const Stats: React.FC = () => (
  <section aria-label="Seamly în cifre" className="container-x py-12">
    <Reveal className="glass-hi grid gap-8 rounded-[var(--radius)] p-8 sm:grid-cols-2 sm:p-10 lg:grid-cols-4">
      {([[0, '', 'editori video necesari pentru plasare'], [100, '%', 'din clipuri verificate brand safety înainte de publicare'], [4, '', 'piețe: RO, Europa Centrală & de Est, UK, DACH'], [100, 'K', 'urmăritori: nano & micro-creatori cu engagement real']] as const).map(([n, s, l]) => (
        <div key={l}>
          <b className="grad-text block text-[clamp(2.4rem,4.5vw,3.4rem)] font-black leading-none tracking-[-0.04em]"><CountUp to={n} suffix={s} /></b>
          <span className="mt-2 block text-sm text-[var(--muted)]">{l}</span>
        </div>
      ))}
    </Reveal>
  </section>
);

/* ---------- FAQ ---------- */
const faqs = [
  ['Am nevoie de un editor video ca să integrez produsul?', 'Nu. Încarci clipul, alegi sponsorul și publicul. Pipeline-ul analizează scenele, găsește locul potrivit, compune produsul real în cadru și rulează automat controlul de calitate.'],
  ['Nu arată produsul ca un autocolant lipit peste video?', 'Nu. Produsul e ancorat pe o suprafață reală din scenă (de exemplu un pervaz), rămâne fix când camera se mișcă, trece în spatele oamenilor care trec prin fața lui și preia lumina și blur-ul de mișcare ale cadrului.'],
  ['Cum funcționează auditul de brand safety?', 'Înainte de orice plasare, un model de viziune verifică fiecare scenă: contextul, conținutul sensibil, marcajele de publicitate (#ad) și cerințele din brief. Scenele nepotrivite sunt excluse automat.'],
  ['Pot participa dacă am o comunitate mică?', 'Da. Seamly e gândit special pentru nano și micro-creatori (1K–100K urmăritori) cu engagement autentic.'],
  ['Pot rula campanii în mai multe țări simultan?', 'Da. Selectezi creatori din România, UE și UK într-un singur brief, iar produsul e plasat în clipurile fiecăruia.'],
];

export const Faq: React.FC = () => (
  <section id="faq" aria-labelledby="faq-title" className="container-x scroll-mt-28 py-24 sm:py-32">
    <SectionHead id="faq-title" center kicker="Întrebări frecvente" title={<>Răspunsuri <span className="grad-text">clare.</span></>} />
    <Reveal className="faq mx-auto grid max-w-[820px] gap-3">
      {faqs.map(([q, a], i) => (
        <details key={q} name="faq" open={i === 0} className="glass-hi rounded-[22px] px-5 transition-colors hover:border-white/15 sm:px-7">
          <summary className="flex min-h-[64px] cursor-pointer items-center justify-between gap-4 py-4 text-[1.05rem] font-semibold">
            {q}
            <Plus className="faq-ic h-5 w-5 shrink-0 text-[var(--pink)]" aria-hidden="true" />
          </summary>
          <p className="pb-6 leading-relaxed text-[var(--muted)]">{a}</p>
        </details>
      ))}
    </Reveal>
  </section>
);

/* ---------- CTA final ---------- */
export const FinalCta: React.FC = () => (
  <section aria-labelledby="cta-title" className="container-x relative mt-8 overflow-x-clip">
    <ChainMark className="pointer-events-none absolute -right-[10%] top-1/2 z-0 h-[min(460px,70vw)] w-[min(460px,70vw)] -translate-y-1/2 opacity-55 [animation:spin_60s_linear_infinite]" />
    <Reveal className="glass-hi glass-liquid relative z-10 overflow-hidden rounded-[40px] px-6 py-16 text-center sm:px-16 sm:py-24">
      <h2 id="cta-title" className="mx-auto mb-5 max-w-[12em] text-[clamp(2.3rem,5.4vw,4.6rem)] font-black leading-[1.02] tracking-[-0.04em]">
        Gata să colaborezi <span className="grad-text">fără cusături?</span>
      </h2>
      <p className="mx-auto max-w-[36em] text-lg text-[var(--muted)]">
        Încarcă un clip și vezi produsul sponsorului integrat în scenă. Fără editor, fără refilmări, fără intermediari.
      </p>
      <div className="mt-9 flex flex-wrap justify-center gap-3">
        <Link to="/studio" className="btn btn-primary btn-shine !h-[52px] !px-7">Încearcă Studio <ArrowRight className="btn-arrow h-4 w-4" aria-hidden="true" /></Link>
        <Link to="/login?mod=cont" className="btn btn-ghost !h-[52px] !px-7">Creează cont gratuit</Link>
      </div>
    </Reveal>
  </section>
);
