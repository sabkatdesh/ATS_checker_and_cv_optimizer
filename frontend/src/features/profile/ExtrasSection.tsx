import { useTranslation } from 'react-i18next';
import { Button } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Input } from '../../components/ui/input';
import { Card } from '../../components/ui/misc';
import { GRANT, PERSONAL, TEACHING, type ExtrasForm, type Row } from './extrasForm';

interface RowsProps {
  name: 'grants' | 'teaching';
  keys: readonly string[];
  rows: Row[];
  onChange: (next: Row[]) => void;
}

function Rows({ name, keys, rows, onChange }: RowsProps) {
  const { t } = useTranslation('profile');
  const main = keys[0]!;
  return (
    <fieldset className="m-0 flex min-w-0 flex-col gap-3 border-0 p-0">
      <legend className="p-0 font-semibold">{t(`extras.${name}`)}</legend>
      {rows.map((row, i) => (
        <div key={i} className="flex flex-col gap-3 border-b border-hairline pb-3">
          {keys.map((key) => (
            <Field key={key} label={t(`extras.fields.${key}` as 'extras.fields.title')}>
              {(p) => <Input {...p} value={row[key] ?? ''} onChange={(e) => onChange(rows.map((r, j) => (j === i ? { ...r, [key]: e.target.value } : r)))} />}
            </Field>
          ))}
          {!row[main]?.trim() && <p role="alert" className="m-0 font-semibold text-danger">{t(`extras.missing.${name}`)}</p>}
          <Button variant="ghost" className="self-start" onClick={() => onChange(rows.filter((_, j) => j !== i))}>{t('remove')}</Button>
        </div>
      ))}
      <Button variant="secondary" className="self-start" onClick={() => onChange([...rows, {}])}>{t(`extras.add.${name}`)}</Button>
    </fieldset>
  );
}

export function ExtrasSection({ value, onChange }: { value: ExtrasForm; onChange: (next: ExtrasForm) => void }) {
  const { t } = useTranslation('profile');
  return (
    <Card className="flex flex-col gap-4">
      <h2 className="m-0 text-lg font-semibold">{t('extras.title')}</h2>
      <p className="m-0 text-muted">{t('extras.note')}</p>
      {(['name_bn', 'headline'] as const).map((key) => (
        <Field key={key} label={t(`extras.fields.${key}`)}>
          {(p) => <Input {...p} maxLength={120} lang={key === 'name_bn' ? 'bn' : undefined} value={value[key]} onChange={(e) => onChange({ ...value, [key]: e.target.value })} />}
        </Field>
      ))}
      {PERSONAL.map((key) => (
        <Field key={key} label={t(`extras.fields.${key}`)}>
          {(p) => <Input {...p} maxLength={key === 'address' ? 240 : 120} value={value.personal[key] ?? ''} onChange={(e) => onChange({ ...value, personal: { ...value.personal, [key]: e.target.value } })} />}
        </Field>
      ))}
      <Rows name="grants" keys={GRANT} rows={value.grants} onChange={(grants) => onChange({ ...value, grants })} />
      <Rows name="teaching" keys={TEACHING} rows={value.teaching} onChange={(teaching) => onChange({ ...value, teaching })} />
    </Card>
  );
}
