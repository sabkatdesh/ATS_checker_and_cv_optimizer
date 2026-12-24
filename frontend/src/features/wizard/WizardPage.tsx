import { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { Page } from '../../components/shell/Page';
import { cn } from '../../components/cn';
import { JobStep } from './JobStep';
import { LookStep } from './LookStep';
import { OptionsStep } from './OptionsStep';
import { SourceStep } from './SourceStep';
import { useStart } from './useStart';
import { STEPS, useWizard } from './useWizard';

export function Component() {
  const { t } = useTranslation('wizard');
  const wizard = useWizard();
  const start = useStart(wizard);
  const heading = useRef<HTMLHeadingElement>(null);
  const shown = useRef(wizard.number);

  useEffect(() => {
    if (shown.current === wizard.number) return;
    shown.current = wizard.number;
    heading.current?.focus();
  }, [wizard.number]);

  return (
    <Page title={t('title')}>
      <ol aria-label={t('progress', { step: wizard.number, total: STEPS.length })} className="m-0 grid list-none grid-cols-4 gap-1 p-0">
        {STEPS.map((id, i) => (
          <li key={id} aria-current={id === wizard.step ? 'step' : undefined} className={cn('flex min-w-0 flex-col gap-1 text-sm', id === wizard.step ? 'font-semibold' : 'text-muted')}>
            <span aria-hidden className={cn('h-2 rounded-full', i < wizard.number ? 'bg-accent' : 'bg-hairline')} />
            {t(`short.${id}`)}
          </li>
        ))}
      </ol>
      <h2 ref={heading} tabIndex={-1} className="m-0 text-xl font-semibold focus-visible:outline-none">{t(`heading.${wizard.step}`)}</h2>
      {wizard.step === 'job' && <JobStep wizard={wizard} />}
      {wizard.step === 'source' && <SourceStep wizard={wizard} />}
      {wizard.step === 'look' && <LookStep wizard={wizard} />}
      {wizard.step === 'price' && <OptionsStep wizard={wizard} start={start} />}
    </Page>
  );
}
