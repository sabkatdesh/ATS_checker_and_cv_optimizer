import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useServices } from '../../../app/context';
import { Button } from '../../../components/ui/button';
import { Dialog } from '../../../components/ui/dialog';

interface Props {
  jobId: string | null;
  open: boolean;
  onClose: () => void;
  /** What is being stopped, when it is not a CV. */
  title?: string;
  /** Told what the person was shown, or null when no amount could be read. */
  onStop: (quoted: { captured: number; released: number } | null) => void;
}

/** The amount is read when the sheet opens: only the server knows what is kept. */
export function StopDialog({ jobId, open, onClose, onStop, title }: Props) {
  const { t } = useTranslation('live');
  const { api } = useServices();
  const quote = useQuery({
    queryKey: ['refund-now', jobId],
    queryFn: () => api.getJob(jobId!),
    enabled: open && !!jobId,
    staleTime: 0,
    gcTime: 0,
    retry: false,
  });
  const refund = quote.data?.refund_now ?? null;
  return (
    <Dialog sheet open={open} onOpenChange={(next) => !next && onClose()} title={title ?? t('stop.title')}>
      {jobId && quote.isPending ? (
        <p className="m-0">{t('stop.asking')}</p>
      ) : refund ? (
        <>
          <p className="m-0">{t('stop.quote', { released: refund.released, total: refund.captured + refund.released })}</p>
          <p className="m-0 text-sm text-muted">{t('stop.mayChange')}</p>
        </>
      ) : (
        <p className="m-0">{t('stop.rules')}</p>
      )}
      <Button variant="destructive" size="lg" onClick={() => onStop(refund)}>
        {refund ? t('stop.confirmFor', { released: refund.released }) : t('stop.confirm')}
      </Button>
      <Button size="lg" onClick={onClose}>{t('stop.keep')}</Button>
    </Dialog>
  );
}
