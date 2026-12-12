import React, { useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';

export const ease = [0.22, 1, 0.36, 1] as const;

/**
 * True once the element's top has passed 92% of the viewport height. Not IntersectionObserver:
 * on a fast scroll or an anchor jump it never reports elements skipped entirely, which would stay hidden.
 */
export const useRevealed = <T extends Element>() => {
  const ref = useRef<T>(null);
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (shown) return;
    let raf = 0;
    const check = () => {
      raf = 0;
      if (ref.current && ref.current.getBoundingClientRect().top < window.innerHeight * 0.92) setShown(true);
    };
    const onScroll = () => { if (!raf) raf = requestAnimationFrame(check); };
    check();
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onScroll, { passive: true });
    return () => { cancelAnimationFrame(raf); window.removeEventListener('scroll', onScroll); window.removeEventListener('resize', onScroll); };
  }, [shown]);
  return [ref, shown] as const;
};

/** Fade-and-rise on scroll into view (MotionConfig reducedMotion="user" drops the movement). */
export const Reveal: React.FC<{ children: React.ReactNode; className?: string; delay?: number; as?: 'div' | 'li' | 'article' }> = ({
  children,
  className,
  delay = 0,
  as = 'div',
}) => {
  const M = motion[as] as typeof motion.div;
  const [ref, shown] = useRevealed<HTMLDivElement>();
  return (
    <M
      ref={ref}
      className={className}
      initial={{ opacity: 0, y: 28 }}
      animate={shown ? { opacity: 1, y: 0 } : { opacity: 0, y: 28 }}
      transition={{ duration: 0.9, ease, delay }}
    >
      {children}
    </M>
  );
};

export const SectionHead: React.FC<{ kicker: string; title: React.ReactNode; children?: React.ReactNode; center?: boolean; id?: string }> = ({
  kicker,
  title,
  children,
  center,
  id,
}) => (
  <Reveal className={`mb-12 sm:mb-16 max-w-3xl ${center ? 'mx-auto text-center' : ''}`}>
    <p className="eyebrow">{kicker}</p>
    <h2 id={id} className="mt-4 text-[clamp(2.1rem,5vw,4rem)] font-black leading-[1.02] tracking-[-0.035em]">{title}</h2>
    {children && <p className={`mt-5 text-lg leading-relaxed text-[var(--muted)] max-w-2xl ${center ? 'mx-auto' : ''}`}>{children}</p>}
  </Reveal>
);
