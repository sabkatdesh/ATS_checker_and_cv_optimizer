import { useTranslation } from 'react-i18next';
import { Button } from '../../components/ui/button';
import type { Start } from './useStart';

/** Stays in reach at the foot of the screen; being sticky, it never hides the end of the page. */
export function PriceBar({ start, onBack }: { start: Start; onBack: () => void }) {
  const { t } = useTranslation('wizard');
  const price = start.quote.data;
  return (
    <div className="sticky bottom-[calc(3.5rem+env(safe-area-inset-bottom))] -mx-4 flex flex-col gap-2 border-t border-hairline bg-surface-1 px-4 py-3 md:bottom-0 md:mx-0 md:rounded-lg md:border">
      {price && (
        <p className="m-0 tabular-nums">
          {t('price.balance', { count: price.available })}
        </p>
      )}
      {price && !price.sufficient && (
        <p role="alert" className="m-0 font-semibold text-danger">{t('price.shortfall', { count: price.price - price.available })}</p>
      )}
      <div className="flex items-center gap-3">
        <Button variant="ghost" onClick={onBack}>{t('back')}</Button>
        <Button size="lg" className="flex-1" loading={start.busy} disabled={!price?.sufficient} onClick={() => void start.start()}>
          {price ? t('price.makeFor', { price: price.price }) : t('price.make')}
        </Button>
      </div>
    </div>
  );
}
