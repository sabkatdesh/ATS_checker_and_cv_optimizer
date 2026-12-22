import { useTranslation } from 'react-i18next';
import { Button } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Input, Textarea } from '../../components/ui/input';
import { Card } from '../../components/ui/misc';
import type { Entry, SectionName } from './profileForm';
import { SECTIONS, type FieldDef } from './sections';

const shown = (entry: Entry, field: FieldDef) => {
  const value = entry[field.key] ?? (field.legacy ? entry[field.legacy] : undefined);
  if (Array.isArray(value)) return value.join(field.kind === 'list' ? ', ' : '\n');
  return value == null ? '' : String(value);
};

function changed(entry: Entry, field: FieldDef, text: string): Entry {
  const next = { ...entry };
  if (field.legacy) delete next[field.legacy];
  // An empty string would fail the server's number fields, so an empty field is left out.
  if (text === '') delete next[field.key];
  else if (field.kind === 'list') next[field.key] = text.split(',').map((s) => s.trimStart());
  else if (field.kind === 'lines' && field.key !== 'description') next[field.key] = text.split('\n');
  else next[field.key] = text;
  return next;
}

export function EntrySection({ name, entries, onChange }: { name: SectionName; entries: Entry[]; onChange: (next: Entry[]) => void }) {
  const { t } = useTranslation('profile');
  const { fields, required } = SECTIONS[name];
  return (
    <Card>
      <fieldset className="m-0 flex min-w-0 flex-col gap-4 border-0 p-0">
        <legend className="p-0 text-lg font-semibold">{t(`sections.${name}`)}</legend>
        {entries.map((entry, i) => {
          const missing = required.filter((key) => !String(entry[key] ?? '').trim());
          return (
            <div key={i} className="flex flex-col gap-3 border-b border-hairline pb-4">
              {fields.map((field) => (
                <Field key={field.key} label={t(`fields.${field.key}` as 'fields.name')}>
                  {(p) => {
                    const common = {
                      ...p,
                      value: shown(entry, field),
                      onChange: (e: { target: { value: string } }) => onChange(entries.map((x, j) => (j === i ? changed(x, field, e.target.value) : x))),
                    };
                    return field.kind === 'lines' ? <Textarea {...common} rows={3} /> : <Input {...common} />;
                  }}
                </Field>
              ))}
              {missing.length > 0 && (
                <p role="alert" className="m-0 font-semibold text-danger">{t(`missing.${name}`)}</p>
              )}
              <Button variant="ghost" className="self-start" onClick={() => onChange(entries.filter((_, j) => j !== i))}>{t('remove')}</Button>
            </div>
          );
        })}
        <Button variant="secondary" className="self-start" onClick={() => onChange([...entries, {}])}>{t('add')}</Button>
      </fieldset>
    </Card>
  );
}
