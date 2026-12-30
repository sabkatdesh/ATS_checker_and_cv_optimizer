import type { ReactNode } from 'react';
import { Link } from 'react-router';
import { Logo } from '../../components/Logo';
import { LEGAL_REVIEWED, UPDATED } from './facts';

export const OPERATOR = import.meta.env.VITE_LEGAL_OPERATOR || 'the operator of CV Optimizer';
export const CONTACT = import.meta.env.VITE_LEGAL_EMAIL || '';

export const Contact = () => (CONTACT ? <a className="text-text" href={`mailto:${CONTACT}`}>{CONTACT}</a> : <>the contact address, which is not published yet</>);

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="m-0 text-xl font-semibold">{title}</h2>
      {children}
    </section>
  );
}

export const List = ({ items }: { items: ReactNode[] }) => (
  <ul className="m-0 flex flex-col gap-2 pl-5">{items.map((item, i) => <li key={i}>{item}</li>)}</ul>
);

export function LegalLayout({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mx-auto flex max-w-2xl flex-col gap-6 px-5 py-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <Link to="/" className="inline-flex min-h-11 items-center rounded-md text-text" aria-label="CV Optimizer home">
          <Logo size={32} />
        </Link>
        <nav aria-label="Legal pages" className="flex flex-wrap gap-4">
          {[['/legal/privacy', 'Privacy'], ['/legal/terms', 'Terms'], ['/legal/data', 'Your data']].map(([to, label]) => (
            <Link key={to} to={to!} className="inline-flex min-h-11 items-center text-text">{label}</Link>
          ))}
        </nav>
      </header>
      <main className="flex flex-col gap-6">
        <h1 className="m-0 text-3xl font-semibold">{title}</h1>
        {!LEGAL_REVIEWED && <p className="m-0 rounded-md border border-hairline bg-surface-2 p-3 font-semibold">Draft, not legally reviewed</p>}
        <p className="m-0 text-muted">Last changed: {UPDATED}</p>
        {children}
      </main>
    </div>
  );
}
