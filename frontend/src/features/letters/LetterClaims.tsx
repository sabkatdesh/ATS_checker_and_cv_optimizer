import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorText } from '../../api/errors';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';
import { Button } from '../../components/ui/button';

/** Statements nothing in the profile supports. The download stays closed while any is left. */
export function LetterClaims({ sessionId, text }: { sessionId: string; text: string }) {
  const { t } = useTranslation('letter');
  const { api } = useServices();
  const { userId } = useAuth();
  const queries = useQueryClient();
  // The saved text is part of the key: a new version is checked again.
  const key = ['letter-check', userId, sessionId, text];
  const check = useQuery({ queryKey: key, queryFn: () => api.checkLetter(sessionId) });
  const confirm = useMutation({
    mutationFn: (id: string) => api.confirmLetter(sessionId, [id]),
    onSuccess: (data) => queries.setQueryData(key, data),
  });
  const claims = check.data?.claims ?? [];
  const failure = check.error ?? confirm.error;
  if (failure) return <p role="alert" className="m-0 font-semibold text-danger">{errorText(failure)}</p>;
  if (!claims.length) return null;

  return (
    <section aria-label={t('check.title')} className="flex flex-col gap-3 rounded-md border border-hairline bg-surface-2 p-3">
      <h3 className="m-0 text-lg font-semibold">{t('check.title')}</h3>
      <p className="m-0">{t('check.body')}</p>
      <ul className="m-0 flex list-none flex-col gap-3 p-0">
        {claims.map((claim) => (
          <li key={claim.id} className="flex flex-col items-start gap-2">
            <p className="m-0 wrap-anywhere">{claim.sentence}</p>
            <p className="m-0 text-sm text-muted">{t(claim.kind === 'skill' ? 'check.skill' : 'check.number', { value: claim.value })}</p>
            <Button variant="secondary" disabled={confirm.isPending} onClick={() => confirm.mutate(claim.id)}>{t('check.confirm')}</Button>
          </li>
        ))}
      </ul>
    </section>
  );
}
