import { useTranslation } from 'react-i18next';
import type { Template } from '../../api/contract';
import { ApiError, errorText } from '../../api/errors';
import { Button } from '../../components/ui/button';
import { Dialog } from '../../components/ui/dialog';
import { useSwitchTemplate } from './hooks/useSwitchTemplate';

/** What switching costs: the difference from the tier already paid, once. Never below zero. */
export function switchCost(paidTier: string | null | undefined, to: Template, all: Template[]): number {
  const paid = all.find((x) => (x.tier ?? 'standard') === (paidTier ?? 'standard'))?.price ?? 0;
  return Math.max(0, (to.price ?? 0) - paid);
}

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  sessionId: string;
  paidTier?: string | null;
  to: Template;
  all: Template[];
  accent?: string;
  balance?: number;
  onSwitched?: (templateId: string) => void;
}

export function SwitchTemplateDialog({ open, onOpenChange, sessionId, paidTier, to, all, accent, balance, onSwitched }: Props) {
  const { t } = useTranslation(['templates', 'common']);
  const mutation = useSwitchTemplate(sessionId);
  const cost = switchCost(paidTier, to, all);
  const short = balance != null && cost > balance ? cost - balance : 0;
  const failure = mutation.error;
  const shortfall = failure instanceof ApiError && failure.code === 'INSUFFICIENT_CREDITS';

  const confirm = () =>
    mutation.mutate({ templateId: to.id, accent }, {
      onSuccess: () => {
        onSwitched?.(to.id);
        onOpenChange(false);
      },
    });

  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={t('switch.title', { name: to.name })} closeLabel={t('common:close')} sheet>
      <p className="m-0">{cost ? t('switch.charge', { count: cost }) : t('switch.free')}</p>
      {balance != null && <p className="m-0 text-sm text-muted">{t('switch.balance', { count: balance })}</p>}
      {(short > 0 || shortfall) && <p role="alert" className="m-0 font-semibold text-danger">{t('switch.short', { missing: short || cost })}</p>}
      {failure && !shortfall && <p role="alert" className="m-0 font-semibold text-danger">{failure instanceof ApiError && failure.code === 'RENDER_FAILED' ? t('switch.failed') : errorText(failure)}</p>}
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="ghost" onClick={() => onOpenChange(false)}>{t('switch.cancel')}</Button>
        <Button loading={mutation.isPending} disabled={short > 0} onClick={confirm}>
          {cost ? t('switch.confirmPaid', { count: cost }) : t('switch.confirm')}
        </Button>
      </div>
    </Dialog>
  );
}
