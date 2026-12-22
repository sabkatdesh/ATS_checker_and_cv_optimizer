import { useInfiniteQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';
import { ErrorState, Skeletons } from '../../components/state/QueryState';
import { QueryState } from '../../components/state/QueryState';
import { Button } from '../../components/ui/button';
import { Badge, Card } from '../../components/ui/misc';
import { UserText } from '../../components/UserText';
import { formatDate, formatNumber } from '../../i18n/format';
import { Page } from '../../components/shell/Page';
import { useBalance } from './useBalance';

export function Component() {
  const { t } = useTranslation(['app', 'common']);
  const { api } = useServices();
  const { userId } = useAuth();
  const balance = useBalance();
  const ledger = useInfiniteQuery({
    queryKey: ['ledger', userId],
    queryFn: ({ pageParam }) => api.getLedger(pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled: !!userId,
  });
  const items = ledger.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <Page title={t('credits.title')}>
      <QueryState query={balance} rows={1}>
        {(b) => (
          <Card>
            <p className="m-0 text-muted">{t('credits.available')}</p>
            <p data-testid="balance" className="m-0 text-6xl font-semibold tabular-nums">{formatNumber(b.balance)}</p>
            {b.held > 0 && <p className="m-0 text-muted">{t('credits.held', { count: b.held })}</p>}
          </Card>
        )}
      </QueryState>
      <Card className="flex flex-col items-start gap-2">
        <h2 className="m-0 text-lg font-semibold">{t('credits.buy')}</h2>
        <p className="m-0 text-muted">{t('credits.buyBody')}</p>
        <Badge>{t('common:comingSoon')}</Badge>
      </Card>
      <section className="flex flex-col gap-3">
        <h2 className="m-0 text-lg font-semibold">{t('credits.history')}</h2>
        {!ledger.data && !ledger.isError && <Skeletons />}
        {ledger.data && items.length === 0 && <p className="m-0 text-muted">{t('credits.empty')}</p>}
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {items.map((item, i) => (
            <li key={item.id ?? i} className="flex items-baseline justify-between gap-3 border-b border-hairline pb-2">
              <span className="min-w-0">
                <UserText className="block">{item.description}</UserText>
                {item.created_at && <span className="text-sm text-muted">{formatDate(item.created_at)}</span>}
              </span>
              <span className="shrink-0 font-semibold tabular-nums">{item.amount > 0 ? `+${item.amount}` : item.amount}</span>
            </li>
          ))}
        </ul>
        {ledger.isError && <ErrorState error={ledger.error} onRetry={() => void (items.length ? ledger.fetchNextPage() : ledger.refetch())} />}
        {ledger.hasNextPage && !ledger.isError && (
          <Button variant="secondary" loading={ledger.isFetchingNextPage} onClick={() => void ledger.fetchNextPage()}>
            {t('credits.more')}
          </Button>
        )}
      </section>
    </Page>
  );
}
