import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useServices } from '../../app/context';
import { QueryState } from '../../components/state/QueryState';
import { Button } from '../../components/ui/button';
import { Dialog } from '../../components/ui/dialog';
import { Badge } from '../../components/ui/misc';

export function TemplatePicker({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const { t } = useTranslation(['work', 'common']);
  const { api } = useServices();
  const [open, setOpen] = useState(false);
  const templates = useQuery({ queryKey: ['templates'], queryFn: api.getTemplates, staleTime: 5 * 60_000 });
  const name = templates.data?.find((x) => x.id === value)?.name ?? value;
  return (
    <>
      <Button variant="secondary" aria-haspopup="dialog" onClick={() => setOpen(true)}>{t('new.template', { name })}</Button>
      <Dialog sheet open={open} onOpenChange={setOpen} title={t('new.choose')} closeLabel={t('common:close')}>
        <QueryState query={templates}>
          {(all) => (
            <fieldset className="m-0 grid gap-3 border-0 p-0 md:grid-cols-2">
              <legend className="sr-only">{t('new.choose')}</legend>
              {all.map((template) => (
                <label key={template.id} className="flex cursor-pointer items-start gap-3 rounded-lg border-2 border-hairline p-3 has-checked:border-accent">
                  <input type="radio" name="template" className="mt-1 size-5 shrink-0 accent-accent" checked={template.id === value} onChange={() => onChange(template.id)} />
                  <span className="min-w-0">
                    <span className="block font-semibold">{template.name}</span>
                    <span className="block text-sm text-muted">{template.description}</span>
                    <Badge tone={template.tier === 'premium' ? 'warning' : 'neutral'}>{template.tier === 'premium' ? t('new.premium') : t('new.free')}</Badge>
                  </span>
                </label>
              ))}
            </fieldset>
          )}
        </QueryState>
      </Dialog>
    </>
  );
}
