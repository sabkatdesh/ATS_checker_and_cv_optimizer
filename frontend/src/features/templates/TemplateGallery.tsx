import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import type { Template } from '../../api/contract';
import { TemplateCard } from './TemplateCard';

/** Templates that suit the user's field come first; the rest keep the catalogue order. */
export function sortByFit(templates: Template[], domain?: string | null): Template[] {
  if (!domain) return templates;
  const fit = (t: Template) => (t.recommended_domains.includes(domain) ? 0 : 1);
  return [...templates].sort((a, b) => fit(a) - fit(b));
}

/**
 * A radio group of template cards: arrow keys move the choice, Space selects, and the visible
 * focus ring follows the keyboard.
 */
export function TemplateGallery({
  templates, value, onChange, domain,
}: { templates: Template[]; value: string; onChange: (id: string) => void; domain?: string | null }) {
  const { t } = useTranslation('templates');
  const ordered = useMemo(() => sortByFit(templates, domain), [templates, domain]);
  return (
    <fieldset className="m-0 grid gap-3 border-0 p-0 sm:grid-cols-2 lg:grid-cols-3">
      <legend className="sr-only">{t('gallery.legend')}</legend>
      {ordered.map((template) => (
        <TemplateCard
          key={template.id}
          template={template}
          selected={template.id === value}
          onSelect={() => onChange(template.id)}
          fits={!!domain && template.recommended_domains.includes(domain)}
        />
      ))}
    </fieldset>
  );
}
