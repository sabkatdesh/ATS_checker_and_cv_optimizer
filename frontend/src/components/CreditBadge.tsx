import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import { useBalance } from '../features/credits/useBalance';
import { Skeleton } from './ui/misc';

export function CreditBadge() {
  const { t } = useTranslation();
  const balance = useBalance();
  return (
    <Link to="/credits" aria-label={balance.data ? undefined : t(balance.isError ? 'badge.unknown' : 'nav.credits')} className="inline-flex min-h-11 items-center rounded-full px-3 font-semibold text-current no-underline">
      {balance.data ? (
        t('badge.label', { count: balance.data.balance })
      ) : balance.isError ? (
        <span aria-hidden>—</span>
      ) : (
        <Skeleton className="h-5 w-20" />
      )}
    </Link>
  );
}
