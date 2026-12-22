import { useTranslation } from 'react-i18next';
import { Logo } from '../../components/Logo';
import { Button } from '../../components/ui/button';
import { stageLabel } from '../../jobs/runProgress';
import type { JobProgress } from '../../jobs/jobProgress';

// The field warms from yellow to pink as the CV is written.
const FIELD = ['#ffd05c', '#ffb13d', '#ff8a4c', '#ff7469', '#f77f9c'];
const LIT: Record<string, number> = { analysis: 1, questions: 2, rewrite: 3, verify: 4, cover_letter: 4 };

export function RunningView({ progress, connection, onStop, stopping }: { progress: JobProgress; connection: string; onStop: () => void; stopping: boolean }) {
  const { t } = useTranslation('work');
  const lit = LIT[progress.stage ?? ''] ?? 0;
  return (
    <div className="flex flex-col items-center gap-5 rounded-xl p-8 text-center text-[#2b0f16] transition-colors duration-700" style={{ backgroundColor: FIELD[lit] }}>
      <Logo size={96} lit={lit} />
      <p role="status" className="m-0 text-xl font-semibold">{stageLabel(progress.stage)}</p>
      {/* The native bar ignores our colours in some browsers. */}
      <div role="progressbar" aria-label={t('session.progress')} aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress.pct} className="h-2 w-full max-w-sm overflow-hidden rounded-full bg-[#2b0f16]/20">
        <div className="h-full rounded-full bg-[#2b0f16] transition-[width] duration-500" style={{ width: `${progress.pct}%` }} />
      </div>
      {connection !== 'live' && <p className="m-0">{t('session.reconnecting')}</p>}
      <Button variant="ghost" className="border-2 border-[#2b0f16] text-[#2b0f16]! hover:bg-transparent!" loading={stopping} onClick={onStop}>{t('session.stop')}</Button>
    </div>
  );
}
