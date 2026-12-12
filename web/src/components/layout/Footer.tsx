import React from 'react';
import { Link } from 'react-router-dom';
import { SeamlyLogo } from '../SeamlyLogo';

const cols = [
  { title: 'Produs', links: [['Cum funcționează', '/#cum'], ['Vezi magia', '/#magie'], ['Studio', '/studio'], ['Agent AI', '/agent']] },
  { title: 'Pentru', links: [['Creatori', '/descopera/creatori'], ['Branduri', '/descopera/branduri'], ['Festivaluri', '/descopera/branduri'], ['Profilul meu', '/profil']] },
  { title: 'Ajutor', links: [['Întrebări frecvente', '/#faq'], ['Creează cont', '/login?mod=cont'], ['Autentificare', '/login']] },
];

export const Footer: React.FC = () => (
  <footer className="relative z-10 mt-24 sm:mt-32 border-t border-[var(--line)]">
    <div className="container-x grid gap-10 py-14 sm:grid-cols-2 lg:grid-cols-[1.6fr_1fr_1fr_1fr]">
      <div className="max-w-xs">
        <Link to="/" aria-label="Seamly, pagina principală" className="group inline-flex min-h-[44px] items-center"><SeamlyLogo /></Link>
        <p className="mt-4 text-sm leading-relaxed text-[var(--muted)]">
          Branduri, festivaluri și creatori, conectați direct. Produsul sponsorului integrat cu AI în clipul deja filmat, fără editor.
        </p>
      </div>
      {cols.map((c) => (
        <nav key={c.title} aria-label={c.title}>
          <h2 className="eyebrow !text-[var(--dim)] mb-3">{c.title}</h2>
          <ul>
            {c.links.map(([label, to]) => (
              <li key={label}>
                <Link to={to} className="inline-flex min-h-[40px] items-center text-sm text-[var(--muted)] transition-colors hover:text-[var(--ink)]">{label}</Link>
              </li>
            ))}
          </ul>
        </nav>
      ))}
    </div>
    <div className="container-x flex flex-col gap-2 border-t border-[var(--line)] py-6 text-xs text-[var(--dim)] sm:flex-row sm:justify-between">
      <span>© 2026 Seamly. Toate drepturile rezervate.</span>
      <span>Făcut cu grijă în România</span>
    </div>
  </footer>
);
