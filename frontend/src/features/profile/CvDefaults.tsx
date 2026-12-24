import { useTranslation } from 'react-i18next';
import { Field } from '../../components/ui/field';
import { Select } from '../../components/ui/input';
import { Card } from '../../components/ui/misc';
import { AccentPalette } from '../templates/AccentPalette';
import { useTemplates } from '../templates/hooks/useTemplates';
import type { ProfileForm } from './profileForm';

/** What a new CV starts with when nothing else is picked. */
export function CvDefaults({ form, onChange }: { form: ProfileForm; onChange: (next: ProfileForm) => void }) {
  const { t } = useTranslation('profile');
  const templates = useTemplates();
  const palette = templates.data?.find((x) => x.id === form.template)?.accent;
  return (
    <Card className="flex flex-col gap-4">
      <h2 className="m-0 text-lg font-semibold">{t('defaults.title')}</h2>
      <Field label={t('defaults.template')}>
        {(p) => (
          <Select {...p} value={form.template} onChange={(e) => onChange({ ...form, template: e.target.value })}>
            {(templates.data ?? [{ id: form.template, name: form.template }]).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </Select>
        )}
      </Field>
      {palette && <AccentPalette palette={palette.palette} defaultColour={palette.default} value={form.accent} onChange={(hex) => onChange({ ...form, accent: hex })} />}
    </Card>
  );
}
