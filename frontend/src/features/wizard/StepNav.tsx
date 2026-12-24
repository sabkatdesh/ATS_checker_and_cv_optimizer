import { useTranslation } from 'react-i18next';
import { Button } from '../../components/ui/button';

export function StepNav({ onBack, onNext, disabled }: { onBack: () => void; onNext: () => void; disabled?: boolean }) {
  const { t } = useTranslation('wizard');
  return (
    <div className="flex items-center justify-between gap-3">
      <Button variant="ghost" onClick={onBack}>{t('back')}</Button>
      <Button size="lg" disabled={disabled} onClick={onNext}>{t('next')}</Button>
    </div>
  );
}
