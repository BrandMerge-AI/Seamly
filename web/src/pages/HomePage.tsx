import React, { useEffect } from 'react';
import { useLocation } from 'react-router-dom';
import { MotionConfig } from 'framer-motion';
import { PageShell } from '../components/layout/PageShell';
import { Hero } from '../components/home/Hero';
import { BeforeAfter } from '../components/home/BeforeAfter';
import { Audience, Campaigns, Faq, Features, FinalCta, Marquee, Stats, Steps } from '../components/home/Sections';

// Cursor spotlight for every .spot card, one delegated listener
const onSpot = (e: React.PointerEvent) => {
  const card = (e.target as HTMLElement).closest?.('.spot') as HTMLElement | null;
  if (!card) return;
  const r = card.getBoundingClientRect();
  card.style.setProperty('--mx', `${e.clientX - r.left}px`);
  card.style.setProperty('--my', `${e.clientY - r.top}px`);
};

export const HomePage: React.FC = () => {
  const { hash } = useLocation();

  // Router links like /#cum don't scroll by themselves
  useEffect(() => {
    if (!hash) return;
    const el = document.getElementById(decodeURIComponent(hash.slice(1)));
    if (el) requestAnimationFrame(() => el.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }));
  }, [hash]);

  useEffect(() => { document.title = 'Seamly — De la brief la campanie, fără cusături'; }, []);

  return (
    <MotionConfig reducedMotion="user">
      <PageShell>
        <div onPointerMove={onSpot}>
          <Hero />
          <Marquee />
          <Steps />
          <BeforeAfter />
          <Features />
          <Audience />
          <Campaigns />
          <Stats />
          <Faq />
          <FinalCta />
        </div>
      </PageShell>
    </MotionConfig>
  );
};
