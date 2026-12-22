import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import type { Session } from '../../api/contract';
import { UserText } from '../../components/UserText';
import { formatDate } from '../../i18n/format';
import { jobTitle, StatusBadge } from './status';

export function SessionSummary({ session }: { session: Session }) {
  const { t } = useTranslation('work');
  return (
    <Link to={`/sessions/${session.thread_id}`} className="flex min-h-16 items-center justify-between gap-3 rounded-lg border border-hairline bg-surface-1 px-4 py-2 text-text no-underline">
      <span className="min-w-0">
        <UserText clamp={1} className="block font-semibold">{jobTitle(session.job_description, t('history.untitled'))}</UserText>
        {session.created_at && <span className="text-sm text-muted">{formatDate(session.created_at)}</span>}
      </span>
      <StatusBadge status={session.status} />
    </Link>
  );
}
