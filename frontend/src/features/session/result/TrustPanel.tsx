import { useTranslation } from 'react-i18next';
import type { Claim, Result } from '../../../api/resultContract';
import { Card } from '../../../components/ui/misc';
import { ClaimCard } from './ClaimCard';

const rank = (c: Claim) => (c.state !== 'open' ? 2 : c.severity === 'hard' ? 0 : 1);

interface Props {
  trust: Result['trust'];
  busy: boolean;
  onChoose: (claimId: string, choice: 'kept' | 'removed' | null) => void;
  onEdit?: (lineId: string) => void;
}

export function TrustPanel({ trust, busy, onChoose, onEdit }: Props) {
  const { t } = useTranslation('result');
  const claims = trust.claims.filter((c) => c.state !== 'resolved').sort((a, b) => rank(a) - rank(b));
  return (
    <section aria-label={t('trust.title')} className="flex flex-col gap-2">
      <h2 className="m-0 text-xl font-semibold">{trust.open_hard ? t('trust.toCheck', { count: trust.open_hard }) : t('trust.title')}</h2>
      {trust.open_hard > 0 && <p className="m-0 text-sm text-muted">{t('trust.title')}</p>}
      {!claims.length && (
        <Card>
          <p className="m-0">{t('trust.clean')}</p>
        </Card>
      )}
      {claims.map((claim) => (
        <ClaimCard
          key={claim.id}
          claim={claim}
          busy={busy}
          onChoose={(choice) => onChoose(claim.id, choice)}
          onEdit={onEdit && claim.line_id ? () => onEdit(claim.line_id!) : undefined}
        />
      ))}
    </section>
  );
}
