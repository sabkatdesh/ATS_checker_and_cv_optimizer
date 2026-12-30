import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorText } from '../../api/errors';
import { useServices } from '../../app/context';
import { NotFound } from '../../app/errors';
import { useAuth } from '../../auth/auth';
import { Button } from '../../components/ui/button';
import { Card } from '../../components/ui/misc';

const MAX_APPROVE = 50;

/** For the owner. The server answers 404 to everyone else, and so does this page. */
export function Component() {
  const { t } = useTranslation('admin');
  const { api } = useServices();
  const { userId } = useAuth();
  const queries = useQueryClient();
  const costs = useQuery({ queryKey: ['admin-costs', userId], queryFn: api.adminCosts, retry: false });
  const bonuses = useQuery({ queryKey: ['admin-bonuses', userId], queryFn: api.adminBonuses, retry: false, enabled: costs.isSuccess });
  const toggle = useMutation({ mutationFn: api.adminSetGeneration, onSuccess: () => queries.invalidateQueries({ queryKey: ['admin-costs', userId] }) });
  const approve = useMutation({ mutationFn: api.adminApprove, onSuccess: () => queries.invalidateQueries({ queryKey: ['admin-bonuses', userId] }) });

  if ((costs.error as { status?: number } | null)?.status === 404) return <NotFound />;
  const failure = costs.error ?? bonuses.error ?? toggle.error ?? approve.error;
  const data = costs.data;
  const held = bonuses.data?.held.slice(0, MAX_APPROVE) ?? [];
  const paused = data?.generation.reason === 'switched_off';

  return (
    <div className="flex flex-col gap-4">
      <h1 className="m-0 text-2xl font-semibold">{t('title')}</h1>
      {failure && <p role="alert" className="m-0 font-semibold text-danger">{errorText(failure)}</p>}
      {data && (
        <>
          <Card className="flex flex-col items-start gap-2">
            <h2 className="m-0 text-lg font-semibold">{t('generation')}</h2>
            <p className="m-0">{data.generation.allowed ? t('open') : t('paused', { reason: data.generation.reason })}</p>
            <Button variant={paused ? 'secondary' : 'destructive'} disabled={toggle.isPending} onClick={() => toggle.mutate(paused)}>
              {t(paused ? 'resume' : 'pause')}
            </Button>
          </Card>
          <Card className="flex flex-col gap-2">
            <h2 className="m-0 text-lg font-semibold">{t('spend')}</h2>
            <p className="m-0 text-2xl font-semibold">
              {data.monthly_budget_usd ? t('of', { spent: data.total_usd, budget: data.monthly_budget_usd }) : t('noBudget', { spent: data.total_usd })}
            </p>
            {data.per_cv_usd && <p className="m-0">{t('perCv', { cost: data.per_cv_usd })}</p>}
            <p className="m-0 text-sm text-muted">{t('fallback', { count: data.fallback_calls, total: data.calls })}</p>
            {([['byStep', data.steps.map((s) => ({ name: s.step, ...s }))], ['byDay', data.days.map((d) => ({ name: d.day, ...d }))]] as const).map(([title, rows]) => (
              <section key={title} className="flex flex-col gap-1">
                <h3 className="m-0 font-semibold">{t(title)}</h3>
                <ul className="m-0 flex list-none flex-col gap-1 p-0">
                  {rows.map((row) => (
                    <li key={row.name} className="flex flex-wrap justify-between gap-2">
                      <span>{row.name}</span>
                      <span className="text-muted">{t('row', { cost: row.cost_usd, calls: row.calls })}</span>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </Card>
        </>
      )}
      {bonuses.data && (
        <Card className="flex flex-col items-start gap-2">
          <h2 className="m-0 text-lg font-semibold">{t('bonuses')}</h2>
          {held.length === 0 ? (
            <p className="m-0">{t('none')}</p>
          ) : (
            <>
              <ul className="m-0 flex list-none flex-col gap-1 p-0">
                {held.map((row) => <li key={row.user_id} className="wrap-anywhere">{row.display_name ?? row.user_id}</li>)}
              </ul>
              <Button disabled={approve.isPending} onClick={() => approve.mutate(held.map((row) => row.user_id))}>
                {t('approve', { count: held.length })}
              </Button>
            </>
          )}
        </Card>
      )}
    </div>
  );
}
