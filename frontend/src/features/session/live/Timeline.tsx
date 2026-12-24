import { Check } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { cn } from '../../../components/cn';

const STEPS = ['analysis', 'questions', 'rewrite', 'verify', 'render', 'cover_letter'] as const;
export type StepId = (typeof STEPS)[number];

export function Timeline({ stage, letter }: { stage: string | null; letter: boolean }) {
  const { t } = useTranslation('live');
  const steps = STEPS.filter((s) => letter || s !== 'cover_letter');
  const at = steps.findIndex((s) => s === stage);
  return (
    <ol aria-label={t('steps.label')} className="m-0 flex list-none flex-col p-0">
      {steps.map((id, i) => {
        const state = i < at ? 'done' : i === at ? 'now' : 'waiting';
        return (
          <li key={id} aria-current={state === 'now' ? 'step' : undefined} className="flex min-h-11 items-center gap-3">
            <span aria-hidden className={cn('grid size-6 shrink-0 place-items-center rounded-full border-2 border-border', state === 'done' && 'border-accent bg-accent text-accent-contrast', state === 'now' && 'border-[6px] border-sun')}>
              {state === 'done' && <Check size={14} />}
            </span>
            <span className={cn('min-w-0 flex-1', state === 'now' && 'font-semibold')}>{t(`steps.${id}`)}</span>
            <span className="text-sm text-muted">{t(`steps.state.${state}`)}</span>
          </li>
        );
      })}
    </ol>
  );
}
