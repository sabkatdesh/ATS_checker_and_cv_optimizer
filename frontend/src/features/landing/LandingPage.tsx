import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import { Logo } from '../../components/Logo';
import { buttonClass } from '../../components/ui/button';
import { Badge } from '../../components/ui/misc';

export function LandingPage() {
  const { t } = useTranslation('app');
  const create = (
    <Link to="/auth/sign-up" className={buttonClass('primary', 'lg')}>{t('landing.create')}</Link>
  );
  return (
    <div className="min-h-dvh bg-surface-1">
      <div className="bg-field text-on-field">
        <header className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-5 py-4">
          <Logo withName size={36} />
          <Link to="/auth/sign-in" className="inline-flex min-h-11 items-center font-semibold text-on-field">{t('landing.signIn')}</Link>
        </header>
        <main id="main" className="mx-auto grid max-w-6xl items-center gap-10 px-5 pt-6 pb-14 lg:grid-cols-2">
          <div className="flex min-w-0 flex-col items-start gap-5">
            <h1 className="m-0 text-[clamp(2.4rem,6vw,4.75rem)] leading-none font-semibold tracking-tight">{t('landing.title')}</h1>
            <p className="m-0 max-w-md text-xl">{t('landing.lead')}</p>
            {create}
          </div>
          <figure className="m-0 min-w-0 rotate-1 rounded-md bg-surface-1 p-6 text-text shadow-xl">
            <Badge>{t('landing.example')}</Badge>
            <p className="m-0 mt-4 text-muted line-through">{t('landing.before')}</p>
            <p className="m-0 mt-2 text-xl font-semibold"><mark className="bg-highlight-ai text-text">{t('landing.after')}</mark></p>
            <figcaption className="mt-4 text-sm text-muted">{t('landing.exampleNote')}</figcaption>
          </figure>
        </main>
      </div>
      <section className="mx-auto max-w-6xl px-5 py-14">
        <h2 className="m-0 mb-6 text-3xl font-semibold">{t('landing.how')}</h2>
        <ol className="m-0 grid list-none gap-6 p-0 md:grid-cols-3">
          {(['step1', 'step2', 'step3'] as const).map((key, i) => (
            <li key={key} className="border-t-4 border-field pt-3 text-lg">
              <span className="block text-3xl font-semibold">{i + 1}</span>
              {t(`landing.${key}`)}
            </li>
          ))}
        </ol>
      </section>
      <section className="mx-auto max-w-6xl px-5 pb-14">
        <h2 className="m-0 text-3xl font-semibold">{t('landing.creditsTitle')}</h2>
        <p className="m-0 mt-2 max-w-xl text-lg text-muted">{t('landing.creditsBody')}</p>
      </section>
      <footer className="bg-field px-5 py-14 text-center text-on-field">
        <h2 className="m-0 mb-5 text-3xl font-semibold">{t('landing.close')}</h2>
        {create}
        <div className="mt-8 flex justify-center"><Logo size={40} /></div>
        <nav aria-label="Legal pages" className="mt-6 flex flex-wrap justify-center gap-5">
          {[['/legal/privacy', 'Privacy'], ['/legal/terms', 'Terms'], ['/legal/data', 'Your data']].map(([to, label]) => (
            <Link key={to} to={to!} className="inline-flex min-h-11 items-center text-on-field">{label}</Link>
          ))}
        </nav>
      </footer>
    </div>
  );
}
