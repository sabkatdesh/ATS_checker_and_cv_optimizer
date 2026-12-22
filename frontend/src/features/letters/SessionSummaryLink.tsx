import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import type { Session } from '../../api/contract';
import { UserText } from '../../components/UserText';
import { jobTitle } from '../history/status';

export function SessionSummaryLink({ session }: { session: Session }) {
  const { t } = useTranslation('work');
  return (
    <Link to={`/cover-letters/${session.thread_id}`} className="flex min-h-14 items-center rounded-lg border border-hairline bg-surface-1 px-4 py-2 text-text no-underline">
      <UserText clamp={2}>{jobTitle(session.job_description, t('history.untitled'))}</UserText>
    </Link>
  );
}
