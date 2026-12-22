import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useServices } from '../../app/context';
import { Field } from '../../components/ui/field';
import { Input, Select } from '../../components/ui/input';
import { Card } from '../../components/ui/misc';
import type { ProfileForm } from './profileForm';

/** What a new CV starts with when nothing else is picked. */
export function CvDefaults({ form, onChange }: { form: ProfileForm; onChange: (next: ProfileForm) => void }) {
  const { t } = useTranslation('profile');
  const { api } = useServices();
  const templates = useQuery({ queryKey: ['templates'], queryFn: api.getTemplates, staleTime: 5 * 60_000 });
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
      <Field label={t('defaults.accent')}>
        {(p) => <Input {...p} type="color" className="w-24! p-1!" value={form.accent} onChange={(e) => onChange({ ...form, accent: e.target.value })} />}
      </Field>
    </Card>
  );
}
