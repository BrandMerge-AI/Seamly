import React, { useId } from 'react';

const A = 'M42 33.7H82.8A12.2 12.2 0 0 1 82.8 58.1H37.8A17.8 17.8 0 0 1 20 40.3';
const B = 'M20 40.3A17.8 17.8 0 0 1 37.8 22.5H62A4 4 0 0 1 66 26.5';

/** Chain-link mark (same geometry as public/favicon.svg). `animated` draws the strokes in on mount. */
export const ChainMark: React.FC<{ className?: string; animated?: boolean; corners?: boolean }> = ({
  className = '',
  animated = false,
  corners = true,
}) => {
  const id = useId().replace(/:/g, '');
  const draw = animated ? 'draw' : undefined;
  const late = animated ? 'draw late' : undefined;
  return (
    <svg
      className={`overflow-visible ${animated ? 'logo-draw' : ''} ${className}`}
      viewBox="0 0 100 100"
      fill="none"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <linearGradient id={`p${id}`} x1="0" y1="1" x2="1" y2="0"><stop offset="0" stopColor="#e7239c" /><stop offset="1" stopColor="#23e76e" /></linearGradient>
        <linearGradient id={`g${id}`} x1="0" y1="1" x2="1" y2="0"><stop offset="0" stopColor="#23e76e" /><stop offset="1" stopColor="#e7239c" /></linearGradient>
      </defs>
      <g transform="rotate(-45 50 50)" strokeWidth="6.3">
        <g className="link"><path className={draw} pathLength={1} d={A} stroke="#e7239c" /><path className={late} pathLength={1} d={B} stroke={`url(#p${id})`} /></g>
        <g transform="rotate(180 50 50)"><g className="link"><path className={draw} pathLength={1} d={A} stroke="#23e76e" /><path className={late} pathLength={1} d={B} stroke={`url(#g${id})`} /></g></g>
      </g>
      {corners && (
        <g className="corners" strokeWidth="2">
          <path d="M26 41V37H30M26 46.5V50.5H30M35.5 50.5H39.5V46.5" stroke="#e7239c" />
          <path d="M60.5 53.5V49.6H64.5M70 49.6H74V53.5M74 59V63H70" stroke="#23e76e" />
          <path d="M68 25.7H74V31.8" stroke="#23e76e" />
          <path d="M26.6 57.5V74H32.3" stroke="#e7239c" />
        </g>
      )}
    </svg>
  );
};

interface Props {
  variant?: 'full' | 'icon';
  className?: string;
}

export const SeamlyLogo: React.FC<Props> = ({ variant = 'full', className = '' }) =>
  variant === 'icon' ? (
    <span className={`inline-flex shrink-0 ${className || 'w-7 h-7'}`} role="img" aria-label="Seamly">
      <ChainMark className="w-full h-full logo-hover" corners={false} />
    </span>
  ) : (
    <span className={`inline-flex items-center gap-2.5 font-black tracking-tight ${className}`}>
      <ChainMark className="w-8 h-8 shrink-0 logo-hover" />
      <span className="text-[var(--ink)] text-[1.18rem] tracking-[-0.02em]">Seamly</span>
    </span>
  );
