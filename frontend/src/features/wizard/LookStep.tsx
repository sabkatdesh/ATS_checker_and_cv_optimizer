import { useTranslation } from 'react-i18next';
import { QueryState } from '../../components/state/QueryState';
import { Field } from '../../components/ui/field';
import { Select } from '../../components/ui/input';
import { AccentPalette } from '../templates/AccentPalette';
import { useTemplates } from '../templates/hooks/useTemplates';
import { TemplateGallery } from '../templates/TemplateGallery';
import { StepNav } from './StepNav';
import { useProfile } from './queries';
import type { Wizard } from './useWizard';

export function LookStep({ wizard }: { wizard: Wizard }) {
  const { t } = useTranslation('wizard');
  const templates = useTemplates();
  const profile = useProfile().data;
  const { form, set } = wizard;
  const value = form.picked ?? profile?.preferred_template ?? 'classic';
  const accent = templates.data?.find((x) => x.id === value)?.accent;
  return (
    <>
      <QueryState query={templates}>
        {(all) => <TemplateGallery templates={all} value={value} onChange={(picked) => set({ picked })} domain={profile?.domain} />}
      </QueryState>
      {accent && (
        <AccentPalette palette={accent.palette} defaultColour={accent.default} value={form.accent ?? accent.default} onChange={(hex) => set({ accent: hex })} />
      )}
      <Field label={t('look.language')}>
        {(p) => (
          <Select {...p} value={form.locale ?? ''} onChange={(e) => set({ locale: e.target.value || null })}>
            <option value="">{t('look.asProfile')}</option>
            <option value="en">{t('look.en')}</option>
            <option value="bn" lang="bn">{t('look.bn')}</option>
          </Select>
        )}
      </Field>
      <StepNav onBack={wizard.back} onNext={wizard.next} />
    </>
  );
}
