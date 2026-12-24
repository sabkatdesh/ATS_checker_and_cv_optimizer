import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SessionState } from '../../api/contract';
import { useBalance } from '../credits/useBalance';
import { Button } from '../../components/ui/button';
import { Dialog } from '../../components/ui/dialog';
import { QueryState } from '../../components/state/QueryState';
import { AccentPalette } from './AccentPalette';
import { PreviewViewer } from './PreviewViewer';
import { SwitchTemplateDialog } from './SwitchTemplateDialog';
import { TemplateGallery } from './TemplateGallery';
import { useTemplates } from './hooks/useTemplates';
import { usePreview } from './hooks/usePreview';

/** The finished CV as page images, with the template and colour choices around it. */
export function ResultPreview({ session, rev, onPreviewing }: { session: SessionState; rev?: number; onPreviewing?: (other: boolean) => void }) {
  const { t } = useTranslation(['templates', 'common']);
  const templates = useTemplates();
  const balance = useBalance();
  const [browsing, setBrowsing] = useState(false);
  const [switching, setSwitching] = useState(false);
  const [templateId, setTemplateId] = useState(session.template_id ?? 'classic');
  const [accent, setAccent] = useState<string | undefined>();
  const current = templates.data?.find((x) => x.id === templateId);
  const preview = usePreview(session.thread_id, { templateId, accent, rev }, { enabled: !!current });
  const differs = templateId !== (session.template_id ?? 'classic');
  // While another template is on screen, the file to download is not the one shown.
  useEffect(() => onPreviewing?.(differs), [differs, onPreviewing]);

  return (
    <section aria-label={t('preview.updating')} className="flex flex-col gap-3">
      <PreviewViewer preview={preview.data} isUpdating={preview.isUpdating} error={preview.error} onExpired={preview.reloadOnce} />
      {current?.accent && (
        <AccentPalette palette={current.accent.palette} defaultColour={current.accent.default} value={accent ?? current.accent.default} onChange={setAccent} />
      )}
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" aria-haspopup="dialog" onClick={() => setBrowsing(true)}>{t('switch.open')}</Button>
        {(differs || accent !== undefined) && current && <Button onClick={() => setSwitching(true)}>{t('switch.confirm')}</Button>}
      </div>
      <Dialog sheet open={browsing} onOpenChange={setBrowsing} title={t('switch.open')} closeLabel={t('common:close')}>
        <QueryState query={templates}>
          {(all) => (
            <TemplateGallery
              templates={all}
              value={templateId}
              domain={session.domain}
              onChange={(id) => {
                setTemplateId(id);
                setAccent(undefined);
                setBrowsing(false);
              }}
            />
          )}
        </QueryState>
      </Dialog>
      {current && (
        <SwitchTemplateDialog
          open={switching}
          onOpenChange={setSwitching}
          sessionId={session.thread_id}
          paidTier={session.paid_tier}
          to={current}
          all={templates.data ?? []}
          accent={accent}
          onSwitched={() => setAccent(undefined)}
          balance={balance.data?.balance}
        />
      )}
    </section>
  );
}
