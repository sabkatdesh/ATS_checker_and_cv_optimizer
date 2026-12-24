import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { useAnnounce } from '../../../components/announce';
import { Logo } from '../../../components/Logo';
import { Button } from '../../../components/ui/button';
import { Progress } from '../../../components/ui/progress';
import type { JobProgress } from '../../../jobs/jobProgress';
import { stageLabel, stageStep } from '../../../jobs/runProgress';
import { Timeline } from './Timeline';
import { useElapsed } from './useElapsed';

interface Props {
  progress: JobProgress;
  connection: string;
  since: string | null | undefined;
  letter: boolean;
  stopping: boolean;
  onStop: () => void;
}

export function LiveView({ progress, connection, since, letter, stopping, onStop }: Props) {
  const { t } = useTranslation('live');
  const announce = useAnnounce();
  const { seconds, slow } = useElapsed(since, progress.events.length);
  const label = stageLabel(progress.stage);
  // Each stage is spoken once; the percentage never is.
  useEffect(() => announce(label), [announce, label]);
  const lit = Math.max(0, stageStep(progress.stage ?? '')) + (progress.stage ? 1 : 0);
  return (
    <>
      <div className="flex flex-col items-center gap-4 rounded-xl bg-field p-6 text-center text-on-field">
        <Logo size={96} lit={Math.min(4, lit)} />
        <p className="m-0 text-xl font-semibold">{label}</p>
        <div className="w-full max-w-sm">
          <Progress value={progress.pct} label={t('progress')} />
        </div>
        <p className="m-0 tabular-nums">{t('elapsed', { pct: progress.pct, seconds })}</p>
        {slow && <p className="m-0 font-semibold">{t('slow')}</p>}
        {connection !== 'live' && <p className="m-0">{t('reconnecting')}</p>}
        <Button variant="secondary" className="border-on-field text-on-field" disabled={stopping} onClick={onStop}>
          {stopping ? t('stop.stopping') : t('stop.button')}
        </Button>
      </div>
      <Timeline stage={progress.stage} letter={letter} />
      <p className="m-0 text-sm text-muted">{t('leave')}</p>
    </>
  );
}
