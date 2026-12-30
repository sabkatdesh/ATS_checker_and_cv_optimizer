import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { errorText } from '../../api/errors';
import { useAuth } from '../../auth/auth';
import { Button } from '../../components/ui/button';
import { Dialog } from '../../components/ui/dialog';
import { useAccount } from './useAccount';

/** What a signed-in person must see on any page: the terms, or a pending deletion. */
export function AccountNotices() {
  const { t, i18n } = useTranslation('account');
  const { signOut } = useAuth();
  const { query, accept, keep } = useAccount();
  const [agreed, setAgreed] = useState(false);
  const account = query.data;
  if (!account) return null;
  const failure = accept.error ?? keep.error;

  return (
    <>
      {account.delete_after && (
        <div role="status" aria-label={t('deletion.label')} className="flex flex-wrap items-center justify-center gap-3 bg-surface-2 px-4 py-2">
          <p className="m-0">{t('deletion.pending', { date: new Date(account.delete_after).toLocaleDateString(i18n.language, { dateStyle: 'long' }) })}</p>
          <Button variant="secondary" disabled={keep.isPending} onClick={() => keep.mutate()}>{t('deletion.keep')}</Button>
          {failure && <p role="alert" className="m-0">{errorText(failure)}</p>}
        </div>
      )}
      {!account.terms_accepted && (
        <Dialog open blocking onOpenChange={() => {}} title={t('terms.title')} description={t('terms.body')}>
          <p className="m-0 flex flex-wrap gap-x-4">
            <a className="inline-flex min-h-11 items-center text-text" href="/legal/terms" target="_blank" rel="noopener">{t('terms.read')}</a>
            <a className="inline-flex min-h-11 items-center text-text" href="/legal/privacy" target="_blank" rel="noopener">{t('terms.privacy')}</a>
          </p>
          <label className="flex min-h-11 cursor-pointer items-start gap-3">
            <input type="checkbox" className="mt-1 size-5 shrink-0 accent-accent" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />
            {t('terms.agree')}
          </label>
          {failure && <p role="alert" className="m-0">{errorText(failure)}</p>}
          <Button disabled={!agreed || accept.isPending} onClick={() => accept.mutate(account.terms_version)}>{t('terms.continue')}</Button>
          <Button variant="ghost" onClick={() => void signOut()}>{t('terms.signOut')}</Button>
        </Dialog>
      )}
    </>
  );
}
