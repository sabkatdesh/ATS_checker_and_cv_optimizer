import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { errorText } from '../../../api/errors';
import { useServices } from '../../../app/context';
import { Button } from '../../../components/ui/button';

interface Props {
  sessionId: string;
  kind: 'cv' | 'cover_letter';
  label: string;
  /** Claims still to decide: the button then leads to them. */
  open?: number;
  onCheck?: () => void;
  /** Decisions the server does not have yet: a file made now would miss them. */
  unsaved?: 'saving' | 'failed';
  onRetry?: () => void;
}

/** Always asks for a new link, so an old one is never followed. */
export function DownloadButton({ sessionId, kind, label, open = 0, onCheck, unsaved, onRetry }: Props) {
  const { t } = useTranslation('result');
  const { api } = useServices();
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);

  async function download() {
    setBusy(true);
    setFailure(null);
    try {
      const file = await api.getDownload(sessionId, kind);
      const link = document.createElement('a');
      link.href = file.url;
      link.download = file.filename;
      link.rel = 'noreferrer';
      link.click();
    } catch (error) {
      setFailure(errorText(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-1">
      <Button size="lg" loading={busy} disabled={!open && !!unsaved} onClick={() => (open ? onCheck?.() : void download())}>
        {open ? t('download.check', { count: open }) : label}
      </Button>
      {open > 0 && <p className="m-0 text-sm text-muted">{t('download.locked')}</p>}
      {!open && unsaved === 'saving' && <p role="status" className="m-0 text-sm text-muted">{t('download.saving')}</p>}
      {!open && unsaved === 'failed' && (
        <div className="flex flex-col items-start gap-1">
          <p className="m-0 text-sm font-semibold">{t('download.unsaved')}</p>
          <Button variant="secondary" onClick={onRetry}>{t('download.retry')}</Button>
        </div>
      )}
      {failure && <p role="alert" className="m-0 font-semibold text-danger">{failure}</p>}
    </div>
  );
}
