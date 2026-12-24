import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import { ApiError, errorText } from '../../api/errors';
import { ErrorState } from '../../components/state/QueryState';
import { Button } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Checkbox, Select } from '../../components/ui/input';
import { Card } from '../../components/ui/misc';
import { PriceBar } from './PriceBar';
import type { Start } from './useStart';
import type { Wizard } from './useWizard';

export function OptionsStep({ wizard, start }: { wizard: Wizard; start: Start }) {
  const { t } = useTranslation('wizard');
  const { form, set } = wizard;
  const { quote, plain, failure, running } = start;
  const price = quote.data;
  const needsProfile = failure instanceof ApiError && failure.code === 'PROFILE_INCOMPLETE';
  const rows = price
    ? ([['template', price.breakdown.tier], ['letter', price.breakdown.cover_letter], ['deep', price.breakdown.deep_tailoring]] as const).filter(([, n]) => n > 0)
    : [];
  return (
    <>
      <Card className="flex flex-col gap-3">
        <Checkbox label={t('price.letter')} checked={form.letter} onChange={(e) => set({ letter: e.target.checked })} />
        {form.letter && (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={t('price.tone')}>
              {(p) => (
                <Select {...p} value={form.tone} onChange={(e) => set({ tone: e.target.value })}>
                  <option value="formal">{t('price.formal')}</option>
                  <option value="conversational">{t('price.conversational')}</option>
                </Select>
              )}
            </Field>
            <Field label={t('price.length')}>
              {(p) => (
                <Select {...p} value={form.length} onChange={(e) => set({ length: e.target.value })}>
                  <option value="short">{t('price.short')}</option>
                  <option value="standard">{t('price.standard')}</option>
                </Select>
              )}
            </Field>
          </div>
        )}
      </Card>
      <Card className="flex flex-col gap-1">
        <Checkbox label={t('price.deep')} checked={form.deep} onChange={(e) => set({ deep: e.target.checked })} />
        <p className="m-0 text-sm text-muted">{t('price.deepNote')}</p>
      </Card>
      {price && (
        <dl className="m-0 tabular-nums">
          {rows.map(([key, value]) => (
            <div key={key} className="flex justify-between gap-4 border-b border-hairline py-2">
              <dt>{t(`price.row.${key}`)}</dt>
              <dd className="m-0">{value}</dd>
            </div>
          ))}
          <div className="flex justify-between gap-4 py-2 font-semibold">
            <dt>{t('price.row.total')}</dt>
            <dd className="m-0">{price.price}</dd>
          </div>
        </dl>
      )}
      {price && !price.sufficient && (
        <Card className="flex flex-col items-start gap-2">
          {plain && plain.price <= price.available && (
            <>
              <p className="m-0">{t('price.fits', { price: plain.price })}</p>
              <Button variant="secondary" onClick={() => set({ picked: 'classic', letter: false, deep: false })}>{t('price.useThat')}</Button>
            </>
          )}
          <Button variant="ghost" disabled>{t('price.buy')}</Button>
        </Card>
      )}
      {failure != null && (
        <div role="alert" className="font-semibold text-danger">
          <p className="m-0">{errorText(failure)}</p>
          {needsProfile && <Link to="/profile" className="inline-flex min-h-11 items-center text-text">{t('price.profile')}</Link>}
          {running && <Link to={`/sessions/${running}`} className="inline-flex min-h-11 items-center text-text">{t('price.running')}</Link>}
        </div>
      )}
      {quote.isError && <ErrorState error={quote.error} onRetry={() => void quote.refetch()} />}
      <PriceBar start={start} onBack={wizard.back} />
    </>
  );
}
