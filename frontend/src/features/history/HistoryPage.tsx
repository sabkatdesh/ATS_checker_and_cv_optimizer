import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import type { Session } from '../../api/contract';
import { Page } from '../../components/shell/Page';
import { EmptyState, QueryState } from '../../components/state/QueryState';
import { buttonClass } from '../../components/ui/button';
import { Card } from '../../components/ui/misc';
import { UserText } from '../../components/UserText';
import { formatDate } from '../../i18n/format';
import { jobTitle, StatusBadge } from './status';
import { useSessions } from './useSessions';

function Row({ session }: { session: Session }) {
  const { t } = useTranslation('work');
  const [open, setOpen] = useState(false);
  const panel = `session-${session.thread_id}`;
  return (
    <Card className="p-0! md:p-0!">
      <button type="button" className="flex w-full cursor-pointer items-center justify-between gap-3 rounded-lg border-0 bg-transparent p-4 text-left text-text" aria-expanded={open} aria-controls={panel} onClick={() => setOpen(!open)}>
        <span className="min-w-0">
          <UserText clamp={2} className="block font-semibold">{jobTitle(session.job_description, t('history.untitled'))}</UserText>
          {session.created_at && <span className="text-sm text-muted">{formatDate(session.created_at)}</span>}
        </span>
        <StatusBadge status={session.status} />
      </button>
      {open && (
        <div id={panel} className="flex flex-col gap-3 px-4 pb-4">
          <UserText as="p" clamp={3} className="m-0 text-muted">{session.job_description}</UserText>
          {session.ats_score != null && <p className="m-0">{t('history.score', { score: session.ats_score })}</p>}
          <div className="flex flex-wrap gap-2">
            {session.pdf_url && <a href={session.pdf_url} className={buttonClass()} target="_blank" rel="noreferrer">{t('session.download')}</a>}
            <Link to={`/sessions/${session.thread_id}`} className={buttonClass('secondary')}>{t('history.open')}</Link>
            {session.cover_letter_text != null && <Link to={`/cover-letters/${session.thread_id}`} className={buttonClass('ghost')}>{t('session.editLetter')}</Link>}
          </div>
        </div>
      )}
    </Card>
  );
}

export function Component() {
  const { t } = useTranslation('work');
  const sessions = useSessions();
  return (
    <Page title={t('history.title')}>
      <QueryState query={sessions}>
        {(all) =>
          all.length === 0 ? (
            <EmptyState title={t('history.empty')} action={<Link to="/new" className={buttonClass()}>{t('new.title')}</Link>} />
          ) : (
            <ul className="m-0 flex list-none flex-col gap-3 p-0">
              {all.map((s) => (
                <li key={s.thread_id}><Row session={s} /></li>
              ))}
            </ul>
          )
        }
      </QueryState>
    </Page>
  );
}
