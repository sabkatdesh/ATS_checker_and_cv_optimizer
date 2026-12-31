import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError, errorText } from '../../api/errors';
import { useAuth } from '../../auth/auth';
import { Button, buttonClass } from '../../components/ui/button';
import { Dialog } from '../../components/ui/dialog';
import { Card } from '../../components/ui/misc';
import { useAccount } from './useAccount';

export function DataSection() {
  const { t } = useTranslation('account');
  const { signOut } = useAuth();
  const { query, remove, export: download } = useAccount();
  const [confirming, setConfirming] = useState(false);
  const stale = remove.error instanceof ApiError && remove.error.code === 'REAUTH_REQUIRED';

  return (
    <Card className="flex flex-col items-start gap-3">
      <h2 className="m-0 text-lg font-semibold">{t('data.title')}</h2>
      <p className="m-0">{t('data.body')}</p>
      <Button variant="secondary" disabled={download.isPending} onClick={() => download.mutate()}>{t('data.prepare')}</Button>
      {download.data && (
        <>
          <a className={buttonClass('secondary')} href={download.data.url}>{t('data.download')}</a>
          <p className="m-0 text-sm text-muted">{t('data.expires')}</p>
        </>
      )}
      {download.error && <p role="alert" className="m-0">{errorText(download.error)}</p>}
      {!query.data?.delete_after && <Button variant="destructive" onClick={() => setConfirming(true)}>{t('deletion.open')}</Button>}
      <Dialog
        open={confirming}
        onOpenChange={(open) => {
          setConfirming(open);
          if (!open) remove.reset();
        }}
        title={t('deletion.title')}
        description={t('deletion.what')}
      >
        {remove.error && <p role="alert" className="m-0">{errorText(remove.error)}</p>}
        {stale ? (
          <Button onClick={() => void signOut()}>{t('deletion.signInAgain')}</Button>
        ) : (
          <Button variant="destructive" disabled={remove.isPending} onClick={() => remove.mutate(undefined, { onSuccess: () => setConfirming(false) })}>{t('deletion.confirm')}</Button>
        )}
        <Button variant="ghost" onClick={() => setConfirming(false)}>{t('deletion.cancel')}</Button>
      </Dialog>
    </Card>
  );
}
