import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import type { Claim } from '../../../api/resultContract';
import { Button } from '../../../components/ui/button';
import { Badge, Card } from '../../../components/ui/misc';
import { UserText } from '../../../components/UserText';

const WHY = ['not_in_source', 'number_not_in_source', 'date_changed', 'inflated'] as const;
const why = (reason: string) => WHY.find((known) => known === reason) ?? 'not_in_source';

/** A number claim arrives as "40 in: the bullet"; only the bullet is the person's to read. */
const quoted = ({ kind, text }: Claim) => (kind === 'number' ? text.replace(/^.*? in: /, '') : text);

interface Props {
  claim: Claim;
  busy: boolean;
  onChoose: (choice: 'kept' | 'removed' | null) => void;
  onEdit?: () => void;
}

export function ClaimCard({ claim, busy, onChoose, onEdit }: Props) {
  const { t } = useTranslation('result');
  const label = useId();
  const open = claim.state === 'open';
  return (
    <Card>
      <article id={`claim-${claim.id}`} aria-labelledby={label} tabIndex={-1} className="flex flex-col gap-2">
        <p className="m-0">
          <span id={label}>
            <Badge tone={open ? (claim.severity === 'hard' ? 'danger' : 'warning') : 'neutral'}>
              {open ? t(`claim.open.${claim.severity}`) : t(`claim.state.${claim.state}`)}
            </Badge>
          </span>
        </p>
        <p className="m-0">
          “<UserText>{quoted(claim)}</UserText>”
        </p>
        <p className="m-0 text-sm text-muted">{t(`claim.why.${why(claim.reason)}`)}</p>
        <div className="flex flex-wrap gap-2">
          {open ? (
            <>
              <Button variant="secondary" disabled={busy} onClick={() => onChoose('kept')}>{t('claim.keep')}</Button>
              {claim.line_id && <Button variant="secondary" disabled={busy} onClick={() => onChoose('removed')}>{t('claim.remove')}</Button>}
              {claim.line_id && onEdit && <Button variant="ghost" onClick={onEdit}>{t('claim.edit')}</Button>}
            </>
          ) : (
            (claim.state === 'kept' || claim.state === 'removed') && (
              <Button variant="ghost" disabled={busy} onClick={() => onChoose(null)}>{t('claim.undo')}</Button>
            )
          )}
        </div>
      </article>
    </Card>
  );
}
