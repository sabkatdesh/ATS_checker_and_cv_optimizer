import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import type { Session } from '../../api/contract';
import { useServices } from '../../app/context';
import { Page } from '../../components/shell/Page';
import { EmptyState, QueryState } from '../../components/state/QueryState';
import { Button, buttonClass } from '../../components/ui/button';
import { Card } from '../../components/ui/misc';
import { UserText } from '../../components/UserText';
import { formatDate } from '../../i18n/format';
import { DownloadButton } from '../session/result/DownloadButton';
import { jobTitle, StatusBadge } from './status';
import { useSessionPages } from './useSessionPages';

function Thumbnail({ path }: { path: string }) {
  const { api } = useServices();
  const [broken, setBroken] = useState(false);
  // The link is signed and runs out: an empty space is better than a broken picture.
  if (broken) return null;
  return <img src={api.assetUrl(path)} alt="" width={48} height={68} loading="lazy" onError={() => setBroken(true)} className="h-17 w-12 shrink-0 rounded-sm border border-hairline object-cover object-top" />;
}

function Row({ session }: { session: Session }) {
  const { t } = useTranslation(['work', 'result']);
  const [open, setOpen] = useState(false);
  const panel = `session-${session.thread_id}`;
  const title = session.title || jobTitle(session.job_description, t('history.untitled'));
  const finished = session.status === 'complete';
  return (
    <Card className="p-0! md:p-0!">
      <button type="button" className="flex w-full cursor-pointer items-center gap-3 rounded-lg border-0 bg-transparent p-4 text-left text-text" aria-expanded={open} aria-controls={panel} onClick={() => setOpen(!open)}>
        {session.thumbnail_url && <Thumbnail path={session.thumbnail_url} />}
        <span className="min-w-0 flex-1">
          <UserText clamp={2} className="block font-semibold">{title}</UserText>
          {session.company && <UserText clamp={1} className="block text-sm">{session.company}</UserText>}
          {session.created_at && <span className="text-sm text-muted">{formatDate(session.created_at)}</span>}
          {!!session.open_claims && <span className="block text-sm font-semibold text-danger">{t('history.check', { count: session.open_claims })}</span>}
        </span>
        <StatusBadge status={session.status} />
      </button>
      {open && (
        <div id={panel} className="flex flex-col items-start gap-3 px-4 pb-4">
          <UserText as="p" clamp={3} className="m-0 text-muted">{session.job_description}</UserText>
          {session.ats_score != null && <p className="m-0">{t('history.score', { score: session.ats_score })}</p>}
          <div className="flex flex-wrap items-start gap-2">
            {finished && !session.open_claims && <DownloadButton sessionId={session.thread_id} kind="cv" label={t('session.download')} />}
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
  const sessions = useSessionPages();
  return (
    <Page title={t('history.title')}>
      <QueryState query={sessions}>
        {(all) =>
          all.length === 0 ? (
            <EmptyState title={t('history.empty')} action={<Link to="/new" className={buttonClass()}>{t('new.title')}</Link>} />
          ) : (
            <>
              <ul className="m-0 flex list-none flex-col gap-3 p-0">
                {all.map((s) => (
                  <li key={s.thread_id}><Row session={s} /></li>
                ))}
              </ul>
              {sessions.hasNextPage && (
                <Button variant="secondary" loading={sessions.isFetchingNextPage} onClick={() => void sessions.fetchNextPage()}>{t('history.more')}</Button>
              )}
            </>
          )
        }
      </QueryState>
    </Page>
  );
}
