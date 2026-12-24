import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { QueryState } from '../../components/state/QueryState';
import { Button } from '../../components/ui/button';
import { Dialog } from '../../components/ui/dialog';
import { TemplateGallery } from '../templates/TemplateGallery';
import { useTemplates } from '../templates/hooks/useTemplates';

export function TemplatePicker({ value, onChange, domain }: { value: string; onChange: (id: string) => void; domain?: string | null }) {
  const { t } = useTranslation(['work', 'common']);
  const [open, setOpen] = useState(false);
  const templates = useTemplates();
  const name = templates.data?.find((x) => x.id === value)?.name ?? value;
  return (
    <>
      <Button variant="secondary" aria-haspopup="dialog" onClick={() => setOpen(true)}>{t('new.template', { name })}</Button>
      <Dialog sheet open={open} onOpenChange={setOpen} title={t('new.choose')} closeLabel={t('common:close')}>
        <QueryState query={templates}>
          {(all) => <TemplateGallery templates={all} value={value} onChange={onChange} domain={domain} />}
        </QueryState>
      </Dialog>
    </>
  );
}
