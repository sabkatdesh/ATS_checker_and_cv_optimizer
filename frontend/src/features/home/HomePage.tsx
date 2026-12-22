import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import { Page } from '../../components/shell/Page';
import { EmptyState, QueryState } from '../../components/state/QueryState';
import { buttonClass } from '../../components/ui/button';
import { Card } from '../../components/ui/misc';
import { SessionSummary } from '../history/SessionSummary';
import { useSessions } from '../history/useSessions';

const ACTIVE = ['running', 'awaiting_hitl', 'awaiting_cover_letter_options'];

export function Component() {
  const { t } = useTranslation('app');
  const sessions = useSessions();
  return (
    <Page title={t('home.title')}>
      <Link to="/new" className={buttonClass('primary', 'lg')}>{t('home.start')}</Link>
      <QueryState query={sessions}>
        {(all) => {
          const current = all.find((s) => ACTIVE.includes(s.status));
          const recent = all.filter((s) => s !== current).slice(0, 3);
          return (
            <>
              {current && (
                <Card className="border-2! border-accent!">
                  <p className="m-0 font-semibold">{current.status === 'running' ? t('home.running') : t('home.waiting')}</p>
                  <Link to={`/sessions/${current.thread_id}`} className="inline-flex min-h-11 items-center text-text">{t('home.open')}</Link>
                </Card>
              )}
              {all.length === 0 && <EmptyState title={t('home.empty')} />}
              {recent.length > 0 && (
                <section className="flex flex-col gap-2">
                  <h2 className="m-0 text-lg font-semibold">{t('home.recent')}</h2>
                  {recent.map((s) => (
                    <SessionSummary key={s.thread_id} session={s} />
                  ))}
                  <Link to="/history" className="inline-flex min-h-11 items-center text-text">{t('home.all')}</Link>
                </section>
              )}
            </>
          );
        }}
      </QueryState>
    </Page>
  );
}
