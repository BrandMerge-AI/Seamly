import React from 'react';
import { AbsoluteFill, Img, interpolate, staticFile, useCurrentFrame } from 'remotion';
import { Background, BrowserFrame, C, ChainMark, ease, FONT, Grad, Half, Kicker, MONO, Phone, Pill, Shot, glass, useIn, useRamp, Words } from './ui';

const clamp = { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' } as const;
const title: React.CSSProperties = { fontFamily: FONT, fontWeight: 900, color: C.ink, letterSpacing: '-0.035em', lineHeight: 1.02 };
const body: React.CSSProperties = { fontFamily: FONT, fontWeight: 500, color: C.muted };

/* 1 ─ Logo draws itself */
export const Intro: React.FC = () => {
  const f = useCurrentFrame();
  const draw = useRamp(4, 62);
  const word = useIn(44);
  const push = interpolate(f, [0, 150], [1, 1.06]);
  return (
    <AbsoluteFill>
      <Background />
      <AbsoluteFill style={{ alignItems: 'center', justifyContent: 'center', transform: `scale(${push})` }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 40 }}>
          <ChainMark size={300} draw={draw} corners={useRamp(55, 75)} glow />
          <div style={{ ...title, fontSize: 210, opacity: word, transform: `translateX(${(1 - word) * -60}px)`, clipPath: `inset(0 ${(1 - word) * 100}% 0 0)` }}>Seamly</div>
        </div>
        <div style={{ ...title, fontWeight: 700, fontSize: 58, marginTop: 30, letterSpacing: '-0.02em' }}>
          <Words text="De la brief la campanie, fără cusături." delay={78} step={4} highlight={['cusături']} />
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

/* 2 ─ The mission sentence */
export const Mission: React.FC = () => {
  const f = useCurrentFrame();
  const n = Math.round(interpolate(f, [10, 70], [0, 80], { ...clamp, easing: ease }));
  return (
    <AbsoluteFill>
      <Background hue="pink" />
      <div style={{ position: 'absolute', right: -30, bottom: -150, ...title, fontSize: 520, opacity: 0.07, color: C.ink }}>{n}%</div>
      <AbsoluteFill style={{ justifyContent: 'center', padding: '0 170px' }}>
        <Kicker style={{ opacity: useIn(0) }}>Misiunea Seamly</Kicker>
        <div style={{ ...title, fontSize: 92, marginTop: 34, maxWidth: 1560 }}>
          <Words text="Simplificăm editarea video cu 80%, eliminăm blocajele și conectăm creatorii cu branduri internaționale." delay={8} step={4} highlight={['80%', 'blocajele', 'internaționale']} />
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

/* 3 ─ The problem: a finished clip without a sponsor */
export const Problem: React.FC = () => {
  const phone = useIn(6, 18);
  const lines = ['Clipul e deja filmat.', 'Sponsorul nu e în cadru.', 'Până acum: refilmare sau editor.'];
  return (
    <AbsoluteFill>
      <Background hue="pink" />
      <AbsoluteFill style={{ justifyContent: 'center', paddingLeft: 170 }}>
        <Kicker style={{ opacity: useIn(0) }}>Problema</Kicker>
        {lines.map((l, i) => {
          const t = useIn(16 + i * 26);
          return <div key={l} style={{ ...title, fontSize: i === 2 ? 56 : 84, color: i === 2 ? C.muted : C.ink, marginTop: i === 0 ? 30 : 18, opacity: t, transform: `translateY(${(1 - t) * 40}px)` }}>{l}</div>;
        })}
      </AbsoluteFill>
      <div style={{ position: 'absolute', right: 230, top: 90, perspective: 1600 }}>
        <div style={{ transform: `translateX(${(1 - phone) * 500}px) rotateY(${-18 + phone * 8}deg) rotateZ(${(1 - phone) * 6}deg)`, opacity: phone }}>
          <Phone w={500}>
            <Half side="before" w={500} h={889} startFrom={45} />
            <div style={{ position: 'absolute', left: 18, top: 18 }}><Pill>Original</Pill></div>
          </Phone>
        </div>
      </div>
    </AbsoluteFill>
  );
};

/* 4 ─ The before/after, frame-locked, with the pipeline stages */
const STAGES = [
  ['Analiză de scenă', 'cadru cu cadru'],
  ['Brand safety', '96 / 100'],
  ['Locul potrivit', 'pieptul bluzei'],
  ['Compoziție & QA', '91 / 100'],
];
export const Magic: React.FC = () => {
  const f = useCurrentFrame();
  const W = 500, H = 889;
  const split = interpolate(f, [30, 110, 170, 250, 320, 400], [100, 0, 0, 62, 38, 50], { ...clamp, easing: ease });
  const phone = useIn(0, 20);
  return (
    <AbsoluteFill>
      <Background />
      <AbsoluteFill style={{ justifyContent: 'center', paddingLeft: 170 }}>
        <Kicker style={{ opacity: useIn(0) }}>Vezi magia</Kicker>
        <div style={{ ...title, fontSize: 96, marginTop: 26 }}>
          <Words text="Același clip." delay={6} />
          <br />
          <Words text="Un sponsor în plus." delay={18} highlight={['sponsor', 'în', 'plus.']} />
        </div>
        <div style={{ marginTop: 50, display: 'grid', gap: 16, width: 760 }}>
          {STAGES.map(([t, v], i) => {
            const start = 60 + i * 55;
            const inn = useIn(start);
            const fill = interpolate(f, [start + 6, start + 40], [0, 1], { ...clamp, easing: ease });
            const done = fill >= 1;
            return (
              <div key={t} style={{ ...glass, borderRadius: 22, padding: '18px 24px', display: 'flex', alignItems: 'center', gap: 20, opacity: inn, transform: `translateX(${(1 - inn) * -60}px)`, position: 'relative', overflow: 'hidden' }}>
                <div style={{ position: 'absolute', left: 0, bottom: 0, height: 3, width: `${fill * 100}%`, background: C.grad }} />
                <span style={{ width: 40, height: 40, borderRadius: 20, display: 'grid', placeItems: 'center', background: done ? C.green : 'rgba(255,255,255,.08)', color: C.bg, fontWeight: 900, fontSize: 24, fontFamily: FONT }}>{done ? '✓' : i + 1}</span>
                <span style={{ fontFamily: FONT, fontWeight: 700, fontSize: 32, color: C.ink, flex: 1 }}>{t}</span>
                <span style={{ fontFamily: MONO, fontSize: 24, color: done ? C.green : C.dim }}>{v}</span>
              </div>
            );
          })}
        </div>
      </AbsoluteFill>
      <div style={{ position: 'absolute', right: 230, top: 70, transform: `translateY(${(1 - phone) * 120}px) scale(${0.92 + phone * 0.08})`, opacity: phone }}>
        <Phone w={W}>
          <Half side="after" w={W} h={H} />
          <Half side="before" w={W} h={H} style={{ clipPath: `inset(0 ${100 - split}% 0 0)` }} />
          <div style={{ position: 'absolute', top: 0, bottom: 0, left: `${split}%`, width: 3, marginLeft: -1.5, background: '#fff', boxShadow: '0 0 24px rgba(255,255,255,.8)' }} />
          <div style={{ position: 'absolute', top: '50%', left: `${split}%`, width: 64, height: 64, margin: '-32px 0 0 -32px', borderRadius: 32, border: '2px solid rgba(255,255,255,.6)', background: 'rgba(255,255,255,.18)', backdropFilter: 'blur(10px)', display: 'grid', placeItems: 'center', color: '#fff', fontSize: 28, fontWeight: 900 }}>⟷</div>
          <div style={{ position: 'absolute', left: 18, top: 18, opacity: split < 14 ? 0 : 1 }}><Pill>Înainte</Pill></div>
          <div style={{ position: 'absolute', right: 18, top: 18, opacity: split > 86 ? 0 : 1 }}><Pill bg="rgba(231,35,156,.88)">După · AI</Pill></div>
        </Phone>
        <div style={{ ...body, fontSize: 22, textAlign: 'center', marginTop: 18, fontFamily: MONO }}>aceleași cadre · sincronizat cadru cu cadru</div>
      </div>
    </AbsoluteFill>
  );
};

/* 5 ─ Scroll through the real homepage */
export const Platform: React.FC = () => {
  const f = useCurrentFrame();
  const FW = 1320;
  const imgH = (16270 / 2880) * FW;
  const y = interpolate(f, [24, 170], [0, imgH * 0.62], { ...clamp, easing: ease });
  const tilt = interpolate(useIn(0, 26), [0, 1], [28, 6]);
  return (
    <AbsoluteFill>
      <Background hue="green" />
      <div style={{ position: 'absolute', top: 54, width: '100%', textAlign: 'center' }}>
        <Kicker style={{ opacity: useIn(0) }} color={C.green}>Platforma</Kicker>
        <div style={{ ...title, fontSize: 64, marginTop: 10 }}><Words text="Totul într-un singur loc." delay={4} highlight={['singur', 'loc.']} /></div>
      </div>
      <div style={{ position: 'absolute', left: (1920 - FW) / 2, top: 210, perspective: 2000 }}>
        <div style={{ transform: `rotateX(${tilt}deg)`, transformOrigin: '50% 0%' }}>
          <BrowserFrame width={FW}>
            <Img src={staticFile('shots/home-full.jpg')} style={{ position: 'absolute', left: 0, top: -y, width: FW, height: imgH }} />
          </BrowserFrame>
        </div>
      </div>
    </AbsoluteFill>
  );
};

/* 6 ─ Studio: upload → processing → result */
const STUDIO = [
  ['studio-upload', 'Încarci clipul', 'MP4 sau MOV, deja filmat.'],
  ['studio-processing', 'AI-ul lucrează', 'Analiză, brand safety, plasare.'],
  ['studio-result', 'Rezultatul', 'Înainte / după + scoruri QA.'],
] as const;
export const Studio: React.FC = () => {
  const f = useCurrentFrame();
  const seg = 110;
  const active = Math.min(2, Math.floor(f / seg));
  const frameIn = useIn(0, 22);
  return (
    <AbsoluteFill>
      <Background />
      <AbsoluteFill style={{ justifyContent: 'center', paddingLeft: 130 }}>
        <Kicker style={{ opacity: useIn(0) }}>Studio</Kicker>
        <div style={{ ...title, fontSize: 76, marginTop: 22, width: 560 }}><Words text="Trei pași. Zero fricțiuni." delay={4} highlight={['Zero', 'fricțiuni.']} /></div>
        <div style={{ marginTop: 44, display: 'grid', gap: 16, width: 520 }}>
          {STUDIO.map(([, t, d], i) => {
            const on = i === active;
            return (
              <div key={t} style={{ ...glass, borderRadius: 22, padding: '20px 24px', opacity: i <= active ? 1 : 0.35, borderColor: on ? 'rgba(231,35,156,.7)' : undefined, transform: `scale(${on ? 1.03 : 1})` }}>
                <div style={{ fontFamily: MONO, fontSize: 18, color: on ? C.pink : C.dim }}>0{i + 1}</div>
                <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 34, color: C.ink }}>{t}</div>
                <div style={{ ...body, fontSize: 22 }}>{d}</div>
              </div>
            );
          })}
        </div>
      </AbsoluteFill>
      <div style={{ position: 'absolute', right: 90, top: 150, perspective: 2200 }}>
        <div style={{ transform: `rotateY(${-16 + frameIn * 6}deg) translateX(${(1 - frameIn) * 300}px)`, opacity: frameIn }}>
          <BrowserFrame width={1140} url="seamly.app/studio">
            {STUDIO.map(([shot], i) => {
              const o = interpolate(f, [i * seg - 12, i * seg + 6], [0, 1], clamp);
              const z = interpolate(f, [i * seg, i * seg + seg + 20], [1, 1.07], clamp);
              return <Shot key={shot} name={shot} style={{ opacity: i === 0 ? 1 : o, transform: `scale(${z})`, transformOrigin: '50% 30%' }} />;
            })}
          </BrowserFrame>
        </div>
      </div>
    </AbsoluteFill>
  );
};

/* 7 ─ Agent AI writes the brief */
export const Agent: React.FC = () => {
  const f = useCurrentFrame();
  const z = interpolate(f, [20, 220], [1, 1.5], { ...clamp, easing: ease });
  const inn = useIn(0, 22);
  const lines = ['Descrii ideea.', 'Agentul scrie brief-ul.', 'Studio face restul.'];
  return (
    <AbsoluteFill>
      <Background hue="green" />
      <div style={{ position: 'absolute', left: 90, top: 150, perspective: 2200 }}>
        <div style={{ transform: `rotateY(${14 - inn * 6}deg) translateX(${(1 - inn) * -300}px)`, opacity: inn }}>
          <BrowserFrame width={1140} url="seamly.app/agent">
            <Shot name="agent-brief" style={{ transform: `scale(${z})`, transformOrigin: '42% 30%' }} />
          </BrowserFrame>
        </div>
      </div>
      <AbsoluteFill style={{ justifyContent: 'center', alignItems: 'flex-end', paddingRight: 130 }}>
        <div style={{ width: 520 }}>
          <Kicker color={C.green} style={{ opacity: useIn(0) }}>Agent AI</Kicker>
          {lines.map((l, i) => {
            const t = useIn(14 + i * 24);
            return <div key={l} style={{ ...title, fontSize: 66, marginTop: 18, opacity: t, transform: `translateY(${(1 - t) * 40}px)` }}>{i === 2 ? <Grad>{l}</Grad> : l}</div>;
          })}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

/* 8 ─ Campaigns with the festival's sponsors (same examples as web/src/data/discover.ts) */
const CAMPAIGNS: [string, string, string, number, string][] = [
  ['BP', 'Beach, Please!', 'Festival Pass & Backstage', 94, 'linear-gradient(135deg,#e7239c,#ff8a00)'],
  ['SE', 'Selly', 'Beach, Please! Vlog Crew', 92, 'linear-gradient(135deg,#ffd200,#e7239c)'],
  ['GR', 'Global Records', 'Artist Backstage', 77, 'linear-gradient(135deg,#8e2de2,#4a00e0)'],
  ['VP', 'Vidra Productions', 'Aftermovie Storyteller', 72, 'linear-gradient(135deg,#00c6ff,#0072ff)'],
  ['CC', 'Coca-Cola', 'Refresh pe plajă', 93, 'linear-gradient(135deg,#e41e26,#ff8a00)'],
  ['LI', 'Lidl', 'Camping Picnic Kit', 87, 'linear-gradient(135deg,#0050aa,#ffd200)'],
  ['eM', 'eMAG', 'Setup Showcase', 91, 'linear-gradient(135deg,#0066ff,#e7239c)'],
  ['OP', 'OPPO', 'Festival Camera Review', 89, 'linear-gradient(135deg,#23e76e,#0ea5e9)'],
  ['OR', 'Orange', 'Conectat la festival', 79, 'linear-gradient(135deg,#ff7900,#e7239c)'],
  ['FD', 'Fashion Days', 'Festival Outfit Drop', 85, 'linear-gradient(135deg,#23e76e,#e7239c)'],
  ['ES', 'Essence', 'Festival Glow Routine', 81, 'linear-gradient(135deg,#f59e0b,#e7239c)'],
  ['TK', 'Takis', 'Spicy Challenge', 68, 'linear-gradient(135deg,#6d28d9,#ff512f)'],
];
export const Campaigns: React.FC = () => {
  const f = useCurrentFrame();
  return (
    <AbsoluteFill>
      <Background />
      <div style={{ position: 'absolute', top: 60, width: '100%', textAlign: 'center' }}>
        <Kicker style={{ opacity: useIn(0) }}>Marketplace</Kicker>
        <div style={{ ...title, fontSize: 72, marginTop: 12 }}><Words text="Sponsori reali. Creatori potriviți." delay={4} highlight={['Creatori', 'potriviți.']} /></div>
      </div>
      <div style={{ position: 'absolute', top: 260, left: 110, right: 110, display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 22, perspective: 1800 }}>
        {CAMPAIGNS.map(([ini, brand, camp, match, g], i) => {
          const start = 20 + (i % 4) * 5 + Math.floor(i / 4) * 16;
          const t = useIn(start, 16);
          const n = Math.round(interpolate(f, [start + 8, start + 50], [0, match], { ...clamp, easing: ease }));
          return (
            <div key={brand} style={{ ...glass, borderRadius: 26, padding: 24, height: 200, opacity: t, transform: `translateY(${(1 - t) * 120}px) rotateX(${(1 - t) * 40}deg)`, display: 'flex', flexDirection: 'column', justifyContent: 'space-between' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
                <span style={{ width: 58, height: 58, borderRadius: 18, background: g, display: 'grid', placeItems: 'center', fontFamily: FONT, fontWeight: 900, fontSize: 22, color: '#fff' }}>{ini}</span>
                <div>
                  <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 28, color: C.ink }}>{brand}</div>
                  <div style={{ ...body, fontSize: 19 }}>{camp}</div>
                </div>
              </div>
              <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between' }}>
                <span style={{ fontFamily: MONO, fontSize: 18, color: C.dim }}>potrivire</span>
                <span style={{ fontFamily: MONO, fontWeight: 600, fontSize: 40, color: C.green }}>{n}%</span>
              </div>
            </div>
          );
        })}
      </div>
      <div style={{ position: 'absolute', bottom: 46, width: '100%', textAlign: 'center', fontFamily: MONO, fontSize: 18, color: C.dim, opacity: useIn(70) }}>
        Exemple de campanii · sponsori ai festivalului Beach, Please! (beach-please.ro/partners)
      </div>
    </AbsoluteFill>
  );
};

/* 9 ─ SCOP: the five goals */
const GOALS: [number, string, string][] = [
  [85, 'viteză', 'livrare în maxim 1 oră'],
  [300, 'conținut', 'de 3–5x mai multe clipuri'],
  [50, 'timp creativ', 'zero blocaje tehnice'],
  [40, 'eficiență globală', 'creatori din alte țări, la un click distanță'],
  [100, 'aliniere cu identitatea brandului', 'brief, editare și aprobare într-un singur loc, fără haos online'],
];
export const Scop: React.FC = () => {
  const f = useCurrentFrame();
  const shine = interpolate(f, [440, 520], [-30, 130], clamp);
  return (
    <AbsoluteFill>
      <Background />
      <div style={{ position: 'absolute', top: 64, width: '100%', textAlign: 'center' }}>
        <div style={{ ...title, fontSize: 120, opacity: useIn(0), letterSpacing: '0.04em' }}><Grad>SCOP</Grad></div>
      </div>
      <div style={{ position: 'absolute', top: 245, left: 210, right: 210, display: 'grid', gap: 18 }}>
        {GOALS.map(([v, label, sub], i) => {
          const start = 24 + i * 72;
          const t = useIn(start, 18);
          const n = Math.round(interpolate(f, [start, start + 44], [0, v], { ...clamp, easing: ease }));
          const current = f >= start && f < start + 72 && i < GOALS.length;
          return (
            <div key={label} style={{ ...glass, borderRadius: 26, height: 128, padding: '0 40px', display: 'flex', alignItems: 'center', gap: 40, opacity: t, transform: `translateX(${(1 - t) * 140}px)`, borderColor: current ? 'rgba(35,231,110,.6)' : undefined, position: 'relative', overflow: 'hidden' }}>
              <div style={{ position: 'absolute', inset: 0, background: `linear-gradient(100deg, transparent ${shine - 12}%, rgba(255,255,255,.10) ${shine}%, transparent ${shine + 12}%)` }} />
              <div style={{ ...title, fontSize: 86, width: 300, textAlign: 'right' }}><Grad>+{n}%</Grad></div>
              <div style={{ width: 2, height: 70, background: C.line }} />
              <div>
                <div style={{ fontFamily: FONT, fontWeight: 800, fontSize: 40, color: C.ink }}>{label}</div>
                <div style={{ ...body, fontSize: 26, marginTop: 2 }}>{sub}</div>
              </div>
            </div>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};

/* 10 ─ Close */
export const Outro: React.FC = () => {
  const f = useCurrentFrame();
  const fadeOut = interpolate(f, [180, 210], [1, 0], clamp);
  const chips = ['0 refilmări', '0 editori', 'livrare în maxim 1 oră'];
  return (
    <AbsoluteFill style={{ opacity: fadeOut }}>
      <Background />
      <AbsoluteFill style={{ alignItems: 'center', justifyContent: 'center' }}>
        <ChainMark size={230} draw={useRamp(0, 50)} corners={useRamp(40, 60)} glow />
        <div style={{ ...title, fontSize: 150, marginTop: 20, opacity: useIn(30) }}>Seamly</div>
        <div style={{ ...title, fontWeight: 700, fontSize: 50, marginTop: 14 }}><Words text="De la brief la campanie, fără cusături." delay={46} step={3} highlight={['cusături.']} /></div>
        <div style={{ display: 'flex', gap: 18, marginTop: 46 }}>
          {chips.map((c, i) => {
            const t = useIn(80 + i * 10);
            return <span key={c} style={{ ...glass, borderRadius: 999, padding: '14px 30px', fontFamily: MONO, fontSize: 26, color: i === 2 ? C.green : C.ink, opacity: t, transform: `translateY(${(1 - t) * 30}px)` }}>{c}</span>;
          })}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
