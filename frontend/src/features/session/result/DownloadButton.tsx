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
}

/** Always asks for a new link, so an old one is never followed. */
export function DownloadButton({ sessionId, kind, label, open = 0, onCheck }: Props) {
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
      <Button size="lg" loading={busy} onClick={() => (open ? onCheck?.() : void download())}>
        {open ? t('download.check', { count: open }) : label}
      </Button>
      {open > 0 && <p className="m-0 text-sm text-muted">{t('download.locked')}</p>}
      {failure && <p role="alert" className="m-0 font-semibold text-danger">{failure}</p>}
    </div>
  );
}
