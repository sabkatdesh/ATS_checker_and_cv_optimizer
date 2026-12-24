import { useTranslation } from 'react-i18next';
import type { Template } from '../../api/contract';
import { useServices } from '../../app/context';
import { Badge } from '../../components/ui/misc';
import { cn } from '../../components/cn';

const TONE = { standard: 'neutral', designed: 'success', premium: 'warning' } as const;

export function TemplateCard({
  template, selected, onSelect, fits,
}: { template: Template; selected: boolean; onSelect: () => void; fits?: boolean }) {
  const { t } = useTranslation('templates');
  const { api } = useServices();
  const tier = (template.tier ?? 'standard') as keyof typeof TONE;
  return (
    <label
      className={cn(
        'flex cursor-pointer flex-col gap-2 rounded-lg border-2 border-hairline bg-surface-1 p-3',
        'has-checked:border-accent has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent',
      )}
    >
      <input type="radio" name="template" className="sr-only" checked={selected} onChange={onSelect} aria-describedby={`${template.id}-meta`} />
      {template.thumbnail_url && (
        <img
          src={api.assetUrl(template.thumbnail_url)}
          alt={t('gallery.thumbAlt', { name: template.name })}
          loading="lazy"
          width={360}
          height={509}
          className="aspect-[360/509] w-full rounded-md border border-hairline bg-surface-2 object-cover object-top"
        />
      )}
      <span className="flex items-start justify-between gap-2">
        <span className="min-w-0 font-semibold">{template.name}</span>
        <span className="shrink-0 text-sm font-semibold tabular-nums">{t('gallery.credits', { count: template.price ?? 0 })}</span>
      </span>
      <span id={`${template.id}-meta`} className="flex flex-wrap gap-1.5">
        <Badge tone={TONE[tier]}>{t(`gallery.tier.${tier}`)}</Badge>
        {template.ats_safe && <Badge>{t('gallery.ats')}</Badge>}
        {template.photo && <Badge>{t('gallery.photo')}</Badge>}
        <Badge>{t('gallery.columns', { count: template.columns ?? 1 })}</Badge>
        {fits && <Badge tone="success">{t('gallery.fits')}</Badge>}
      </span>
      <span className="text-sm text-muted">{template.description}</span>
    </label>
  );
}
