import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { Profile } from '../../api/contract';
import { asResult } from '../../api/endpoints';
import { useServices } from '../../app/context';
import { Button } from '../../components/ui/button';
import { Dialog } from '../../components/ui/dialog';
import { Field } from '../../components/ui/field';
import { Textarea } from '../../components/ui/input';
import { runImport, trackImport, type Tracked } from '../../jobs/importFlow';
import { openJobStream } from '../../jobs/jobStream';
import { fromImport } from './fromImport';

export function ImportDialog({ onImported }: { onImported: (p: Profile) => void }) {
  const { t } = useTranslation(['profile', 'common']);
  const { api, getToken, apiUrl, fetchImpl } = useServices();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const tracked = useRef<Tracked | null>(null);
  const run = useRef(0);

  // Leaving the page or closing the dialog stops watching the job.
  const stop = () => {
    run.current += 1;
    tracked.current?.cancel();
    setBusy(false);
  };
  useEffect(() => stop, []);

  async function read() {
    setError(null);
    if (text.trim().length < 100) return setError(t('import.short'));
    setBusy(true);
    const mine = ++run.current;
    const outcome = await runImport({
      start: () => asResult(api.importCv(text)),
      getToken,
      getResult: (id) => asResult(api.getImportResult(id)),
      isMounted: () => run.current === mine,
      onTracking: (job) => (tracked.current = job),
      track: (options) => trackImport({ ...options, open: (o) => openJobStream({ ...o, baseUrl: apiUrl, fetchImpl }) }),
    });
    if (!outcome) return;
    setBusy(false);
    if (outcome.error !== undefined) return setError(outcome.error);
    onImported(fromImport(outcome.profile));
    setText('');
    setOpen(false);
  }

  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>{t('import.open')}</Button>
      <Dialog open={open} onOpenChange={(next) => { if (!next) stop(); setOpen(next); }} title={t('import.title')} description={t('import.lead')} closeLabel={t('common:close')}>
        <Field label={t('import.label')} error={error ?? undefined}>
          {(p) => <Textarea {...p} rows={10} maxLength={15000} value={text} onChange={(e) => setText(e.target.value)} />}
        </Field>
        <Button loading={busy} onClick={() => void read()}>{t('import.read')}</Button>
      </Dialog>
    </>
  );
}
