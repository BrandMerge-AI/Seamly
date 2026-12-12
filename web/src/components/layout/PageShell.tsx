import React from 'react';
import { Navbar } from '../Navbar';
import { Footer } from './Footer';

/** Every page: ambient background, floating glass navbar, footer. */
export const PageShell: React.FC<{ children: React.ReactNode; footer?: boolean }> = ({ children, footer = true }) => (
  <div className="relative min-h-screen bg-[var(--bg)] text-[var(--ink)] overflow-x-clip">
    <div className="ambient" aria-hidden="true" />
    <Navbar />
    <main id="continut" tabIndex={-1} className="relative z-10 outline-none">{children}</main>
    {footer && <Footer />}
  </div>
);
