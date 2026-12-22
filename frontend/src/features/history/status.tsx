import { useTranslation } from 'react-i18next';
import type { SessionStatus } from '../../api/contract';
import { Badge } from '../../components/ui/misc';

const TONE = {
  running: 'neutral', awaiting_hitl: 'warning', awaiting_cover_letter_options: 'warning', complete: 'success',
  error: 'danger', cancelled: 'neutral', expired: 'neutral', ineligible: 'danger',
} as const;

export function StatusBadge({ status }: { status: SessionStatus }) {
  const { t } = useTranslation('work');
  return <Badge tone={TONE[status]}>{t(`status.${status}`)}</Badge>;
}

/** The first line of the job post stands in for a title until the API sends one. */
export const jobTitle = (jobDescription: string, fallback: string) =>
  jobDescription.split(/[\n.]/)[0]!.trim().slice(0, 80) || fallback;
