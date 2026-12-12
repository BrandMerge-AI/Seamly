import React from 'react';
import { AbsoluteFill, Easing, Img, interpolate, OffthreadVideo, spring, staticFile, useCurrentFrame, useVideoConfig } from 'remotion';

// Same tokens as web/src/index.css
export const C = {
  bg: '#07070b',
  bg2: '#0d0d14',
  ink: '#f5f5f7',
  muted: '#a1a1aa',
  dim: '#71717a',
  pink: '#e7239c',
  green: '#23e76e',
  line: 'rgba(255,255,255,0.09)',
  grad: 'linear-gradient(120deg, #e7239c, #23e76e)',
};
export const FONT = "'Satoshi', system-ui, 'Segoe UI', sans-serif";
export const MONO = "'JetBrains Mono', ui-monospace, monospace";
export const ease = Easing.bezier(0.22, 1, 0.36, 1);

/** 0→1 spring starting at `delay` frames. */
export const useIn = (delay = 0, damping = 200, durationInFrames?: number) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return spring({ frame: frame - delay, fps, config: { damping }, durationInFrames });
};

/** Eased 0→1 between two frames. */
export const useRamp = (from: number, to: number) => {
  const frame = useCurrentFrame();
  return interpolate(frame, [from, to], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: ease });
};

/** Dark stage with the site's drifting pink/green glow, a fine grid and grain. */
export const Background: React.FC<{ hue?: 'pink' | 'green' | 'both' }> = ({ hue = 'both' }) => {
  const f = useCurrentFrame();
  const a = Math.sin(f / 90) * 120, b = Math.cos(f / 110) * 140;
  return (
    <AbsoluteFill style={{ background: C.bg, overflow: 'hidden' }}>
      {hue !== 'green' && <div style={{ position: 'absolute', width: 1400, height: 1400, left: -380 + a, top: -560 + b * 0.5, borderRadius: '50%', background: 'radial-gradient(circle, rgba(231,35,156,.42), transparent 62%)', filter: 'blur(40px)' }} />}
      {hue !== 'pink' && <div style={{ position: 'absolute', width: 1300, height: 1300, right: -420 - a, bottom: -600 - b * 0.4, borderRadius: '50%', background: 'radial-gradient(circle, rgba(35,231,110,.30), transparent 62%)', filter: 'blur(40px)' }} />}
      <AbsoluteFill style={{ backgroundImage: 'linear-gradient(rgba(255,255,255,.035) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,.035) 1px, transparent 1px)', backgroundSize: '64px 64px', maskImage: 'radial-gradient(ellipse at center, black 30%, transparent 75%)', transform: `translateY(${(f * 0.4) % 64}px)` }} />
      <AbsoluteFill style={{ opacity: 0.07, mixBlendMode: 'overlay' }}>
        <svg width="100%" height="100%"><filter id="n"><feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed={f % 7} /></filter><rect width="100%" height="100%" filter="url(#n)" /></svg>
      </AbsoluteFill>
      <AbsoluteFill style={{ background: 'radial-gradient(ellipse at center, transparent 55%, rgba(0,0,0,.65))' }} />
    </AbsoluteFill>
  );
};

const A = 'M42 33.7H82.8A12.2 12.2 0 0 1 82.8 58.1H37.8A17.8 17.8 0 0 1 20 40.3';
const B = 'M20 40.3A17.8 17.8 0 0 1 37.8 22.5H62A4 4 0 0 1 66 26.5';

/** The Seamly chain mark (web/src/components/SeamlyLogo.tsx). `draw` 0→1 strokes it in. */
export const ChainMark: React.FC<{ size: number; draw?: number; corners?: number; glow?: boolean }> = ({ size, draw = 1, corners = 1, glow = false }) => {
  const p1 = Math.min(1, draw * 1.6), p2 = Math.max(0, Math.min(1, draw * 1.6 - 0.6));
  const dash = (p: number) => ({ strokeDasharray: 1, strokeDashoffset: 1 - p });
  return (
    <svg width={size} height={size} viewBox="0 0 100 100" fill="none" strokeLinecap="round" strokeLinejoin="round" style={{ overflow: 'visible', filter: glow ? 'drop-shadow(0 0 28px rgba(231,35,156,.55)) drop-shadow(0 0 40px rgba(35,231,110,.35))' : undefined }}>
      <defs>
        <linearGradient id="cp" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stopColor={C.pink} /><stop offset="1" stopColor={C.green} /></linearGradient>
        <linearGradient id="cg" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stopColor={C.green} /><stop offset="1" stopColor={C.pink} /></linearGradient>
      </defs>
      <g transform="rotate(-45 50 50)" strokeWidth="6.3">
        <path pathLength={1} d={A} stroke={C.pink} style={dash(p1)} /><path pathLength={1} d={B} stroke="url(#cp)" style={dash(p2)} />
        <g transform="rotate(180 50 50)"><path pathLength={1} d={A} stroke={C.green} style={dash(p1)} /><path pathLength={1} d={B} stroke="url(#cg)" style={dash(p2)} /></g>
      </g>
      <g strokeWidth="2" style={{ opacity: corners }}>
        <path d="M26 41V37H30M26 46.5V50.5H30M35.5 50.5H39.5V46.5" stroke={C.pink} />
        <path d="M60.5 53.5V49.6H64.5M70 49.6H74V53.5M74 59V63H70" stroke={C.green} />
        <path d="M68 25.7H74V31.8" stroke={C.green} />
        <path d="M26.6 57.5V74H32.3" stroke={C.pink} />
      </g>
    </svg>
  );
};

export const Grad: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <span style={{ background: C.grad, WebkitBackgroundClip: 'text', backgroundClip: 'text', color: 'transparent' }}>{children}</span>
);

export const Kicker: React.FC<{ children: React.ReactNode; color?: string; style?: React.CSSProperties }> = ({ children, color = C.pink, style }) => (
  <div style={{ fontFamily: MONO, fontSize: 22, letterSpacing: '.22em', textTransform: 'uppercase', color, fontWeight: 600, ...style }}>{children}</div>
);

export const glass: React.CSSProperties = {
  background: 'linear-gradient(160deg, rgba(255,255,255,.09), rgba(255,255,255,.025))',
  border: '1px solid rgba(255,255,255,.14)',
  boxShadow: '0 30px 80px rgba(0,0,0,.55), inset 0 1px 0 rgba(255,255,255,.12)',
  backdropFilter: 'blur(18px)',
};

/** Text that rises in word by word with a blur. */
export const Words: React.FC<{ text: string; delay?: number; step?: number; style?: React.CSSProperties; highlight?: string[] }> = ({ text, delay = 0, step = 3, style, highlight = [] }) => {
  const frame = useCurrentFrame();
  return (
    <span style={style}>
      {text.split(' ').map((w, i) => {
        const t = interpolate(frame - delay - i * step, [0, 14], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: ease });
        const hot = highlight.some((h) => w.toLowerCase().includes(h.toLowerCase()));
        return (
          <span key={i} style={{ display: 'inline-block', opacity: t, transform: `translateY(${(1 - t) * 40}px)`, filter: `blur(${(1 - t) * 12}px)`, marginRight: '0.26em' }}>
            {hot ? <Grad>{w}</Grad> : w}
          </span>
        );
      })}
    </span>
  );
};

/** macOS-style browser window around a site screenshot. */
export const BrowserFrame: React.FC<{ width: number; url?: string; children: React.ReactNode; style?: React.CSSProperties }> = ({ width, url = 'seamly.app', children, style }) => (
  <div style={{ width, borderRadius: 22, overflow: 'hidden', ...glass, background: C.bg2, ...style }}>
    <div style={{ height: 44, display: 'flex', alignItems: 'center', gap: 9, padding: '0 18px', borderBottom: `1px solid ${C.line}`, background: 'rgba(255,255,255,.04)' }}>
      {['#ff5f57', '#febc2e', '#28c840'].map((c) => <span key={c} style={{ width: 13, height: 13, borderRadius: 7, background: c }} />)}
      <div style={{ marginLeft: 18, flex: 1, maxWidth: 520, height: 26, borderRadius: 13, background: 'rgba(255,255,255,.06)', color: C.muted, fontFamily: MONO, fontSize: 14, display: 'flex', alignItems: 'center', paddingLeft: 14 }}>{url}</div>
    </div>
    <div style={{ position: 'relative', width, height: (width * 900) / 1440, overflow: 'hidden' }}>{children}</div>
  </div>
);

export const Shot: React.FC<{ name: string; style?: React.CSSProperties }> = ({ name, style }) => (
  <Img src={staticFile(`shots/${name}.jpg`)} style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover', ...style }} />
);

/**
 * One half of the demo clip: public/before.mp4 / after.mp4 are the halves of web/public/demo/compare.mp4, pre-cut at
 * phone size (README) so the render fits in little memory. Remotion extracts the exact frame for every element, so a
 * before/after split stays frame-locked.
 */
export const Half: React.FC<{ side: 'before' | 'after'; w: number; h: number; startFrom?: number; style?: React.CSSProperties }> = ({ side, w, h, startFrom = 0, style }) => (
  <div style={{ position: 'absolute', inset: 0, overflow: 'hidden', ...style }}>
    <OffthreadVideo src={staticFile(`${side}.mp4`)} muted startFrom={startFrom} style={{ width: w, height: h, objectFit: 'cover' }} />
  </div>
);

export const Phone: React.FC<{ w: number; children: React.ReactNode; style?: React.CSSProperties }> = ({ w, children, style }) => {
  const h = (w * 16) / 9;
  return (
    <div style={{ padding: 10, borderRadius: 46, ...glass, ...style }}>
      <div style={{ position: 'relative', width: w, height: h, borderRadius: 38, overflow: 'hidden', background: '#000' }}>{children}</div>
    </div>
  );
};

export const Pill: React.FC<{ children: React.ReactNode; bg?: string; style?: React.CSSProperties }> = ({ children, bg = 'rgba(0,0,0,.55)', style }) => (
  <span style={{ padding: '8px 18px', borderRadius: 999, background: bg, color: C.ink, fontFamily: FONT, fontWeight: 700, fontSize: 22, backdropFilter: 'blur(8px)', ...style }}>{children}</span>
);
