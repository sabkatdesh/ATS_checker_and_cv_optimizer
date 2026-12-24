import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';
import { Page } from '../../components/shell/Page';
import { EmptyState, QueryState } from '../../components/state/QueryState';
import { buttonClass } from '../../components/ui/button';
import { LeaveLetter, LetterPanel } from './LetterPanel';
import { SessionSummaryLink } from './SessionSummaryLink';
import { useSessions } from '../history/useSessions';
import { useLetterDraft } from './useLetterDraft';

function One({ threadId }: { threadId: string }) {
  const { api } = useServices();
  const { userId } = useAuth();
  const session = useQuery({ queryKey: ['session', userId, threadId], queryFn: () => api.getStatus(threadId), enabled: !!userId });
  const letter = useLetterDraft();
  return (
    <QueryState query={session}>
      {(data) => (
        <>
          <LetterPanel session={data} draft={letter.draft} setDraft={letter.setDraft} />
          <LeaveLetter blocker={letter.blocker} />
        </>
      )}
    </QueryState>
  );
}

function All() {
  const { t } = useTranslation('work');
  const sessions = useSessions();
  return (
    <QueryState query={sessions}>
      {(all) => {
        const letters = all.filter((s) => s.cover_letter_text != null);
        if (!letters.length) return <EmptyState title={t('letters.empty')} action={<Link to="/new" className={buttonClass()}>{t('new.title')}</Link>} />;
        return (
          <ul className="m-0 flex list-none flex-col gap-2 p-0">
            {letters.map((s) => (
              <li key={s.thread_id}><SessionSummaryLink session={s} /></li>
            ))}
          </ul>
        );
      }}
    </QueryState>
  );
}

export function Component() {
  const { t } = useTranslation('work');
  const { id } = useParams();
  return <Page title={t('letters.title')}>{id ? <One key={id} threadId={id} /> : <All />}</Page>;
}
