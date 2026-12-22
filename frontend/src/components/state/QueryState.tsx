import type { UseQueryResult } from '@tanstack/react-query';
import { useEffect, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError, errorText } from '../../api/errors';
import { Button } from '../ui/button';
import { Card, Skeleton } from '../ui/misc';

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useTranslation(['common', 'errors']);
  const id = error instanceof ApiError ? error.requestId : null;
  return (
    <Card className="flex flex-col items-start gap-3">
      <p role="alert" className="m-0 font-semibold">{errorText(error)}</p>
      {onRetry && <Button variant="secondary" onClick={onRetry}>{t('retry')}</Button>}
      {id && <p className="m-0 text-sm text-muted">{t('errors:support', { id })}</p>}
    </Card>
  );
}

export const EmptyState = ({ title, action }: { title: string; action?: ReactNode }) => (
  <Card className="flex flex-col items-start gap-3">
    <p className="m-0">{title}</p>
    {action}
  </Card>
);

/** Skeletons only after 300ms, so a fast answer does not flash. */
export function Skeletons({ rows = 3 }: { rows?: number }) {
  const { t } = useTranslation();
  const [show, setShow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setShow(true), 300);
    return () => clearTimeout(timer);
  }, []);
  return (
    <div role="status" aria-label={t('loading')} className="flex min-h-24 flex-col gap-3">
      {show && Array.from({ length: rows }, (_, i) => <Skeleton key={i} className="h-16 w-full" />)}
    </div>
  );
}

/** The only way views render server data, so every view has every state. */
export function QueryState<T>({ query, children, rows }: { query: UseQueryResult<T>; children: (data: T) => ReactNode; rows?: number }) {
  if (query.data !== undefined) return <>{children(query.data)}</>;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  return <Skeletons rows={rows} />;
}
