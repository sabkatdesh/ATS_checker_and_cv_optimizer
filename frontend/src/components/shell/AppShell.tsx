import { Ellipsis } from 'lucide-react';
import { useContext, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, NavLink, Outlet, useLocation } from 'react-router';
import { FlagsContext } from '../../app/flags';
import { useWide } from '../../app/useWide';
import { useSignupBonus } from '../../auth/bonus';
import { cn } from '../cn';
import { CreditBadge } from '../CreditBadge';
import { Logo } from '../Logo';
import { Dialog } from '../ui/dialog';
import { NAV, type NavItem } from './navItems';

const ITEM = 'flex min-h-14 flex-col items-center justify-center gap-0.5 rounded-md text-sm text-muted no-underline aria-[current=page]:font-semibold aria-[current=page]:text-text md:min-h-11 md:flex-row md:justify-start md:gap-3 md:px-3 md:text-base md:aria-[current=page]:bg-surface-2';

function Item({ item, onClick }: { item: NavItem; onClick?: () => void }) {
  const { t } = useTranslation();
  return (
    <NavLink to={item.to} end={item.to === '/'} className={ITEM} onClick={onClick}>
      <item.icon size={20} aria-hidden />
      <span>{t(`nav.${item.labelKey}`)}</span>
    </NavLink>
  );
}

export function AppShell() {
  const { t } = useTranslation();
  const flags = useContext(FlagsContext);
  const [more, setMore] = useState(false);
  const { pathname } = useLocation();
  const bonus = useSignupBonus();
  const wide = useWide();
  const items = NAV.filter((i) => !i.flag || flags[i.flag]);
  const primary = items.filter((i) => i.slot === 'primary');
  const rest = items.filter((i) => i.slot === 'more');

  useEffect(() => {
    // Braces matter: newer browsers return a promise here, which React would call as a clean-up.
    window.scrollTo(0, 0);
  }, [pathname]);

  return (
    <div className="min-h-dvh md:grid md:grid-cols-[15rem_minmax(0,1fr)]">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[var(--z-toast)] focus:rounded-full focus:bg-accent focus:px-4 focus:py-2 focus:text-accent-contrast">{t('skip')}</a>
      {/* One nav: a bottom bar on phones, a side bar from md. */}
      <nav aria-label={t('nav.main')} className="fixed inset-x-0 bottom-0 z-[var(--z-nav)] border-t border-hairline bg-surface-1 pb-[env(safe-area-inset-bottom)] md:sticky md:top-0 md:h-dvh md:border-t-0 md:border-r md:p-4">
        <Link to="/" className="mb-6 hidden w-fit rounded-md p-1 text-text no-underline md:inline-flex">
          <Logo size={40} />
        </Link>
        <ul className="m-0 grid list-none grid-cols-5 p-0 md:flex md:flex-col md:gap-1">
          {primary.map((item) => (
            <li key={item.to}><Item item={item} /></li>
          ))}
          {wide ? (
            rest.map((item) => (
              <li key={item.to}><Item item={item} /></li>
            ))
          ) : (
            <li>
              <button type="button" className={cn(ITEM, 'w-full cursor-pointer border-0 bg-transparent')} onClick={() => setMore(true)}>
                <Ellipsis size={20} aria-hidden />
                <span>{t('nav.more')}</span>
              </button>
            </li>
          )}
        </ul>
      </nav>
      <div className="min-w-0 pb-24 md:pb-0">
        <header className="flex items-center justify-between gap-3 px-4 py-2 md:justify-end md:px-8">
          <Link to="/" className="inline-flex min-h-11 items-center rounded-md text-text md:hidden">
            <Logo size={32} />
          </Link>
          <CreditBadge />
        </header>
        {bonus === 'pending_review' && <p role="status" className="m-0 px-4 py-2 text-center">{t('bonusPending')}</p>}
        <main id="main">
          <Outlet />
        </main>
      </div>
      <Dialog sheet open={more} onOpenChange={setMore} title={t('nav.more')} closeLabel={t('close')}>
        <ul className="m-0 flex list-none flex-col gap-1 p-0">
          {rest.map((item) => (
            <li key={item.to}><Item item={item} onClick={() => setMore(false)} /></li>
          ))}
        </ul>
      </Dialog>
    </div>
  );
}
