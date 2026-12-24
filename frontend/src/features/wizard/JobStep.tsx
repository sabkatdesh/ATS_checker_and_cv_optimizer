import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { errorText } from '../../api/errors';
import { useServices } from '../../app/context';
import { Button } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Textarea } from '../../components/ui/input';
import { hasBengali } from '../../components/UserText';
import { MIN_JD, type Wizard } from './useWizard';

const REASONS = ['EMPTY', 'TOO_LONG', 'GIBBERISH', 'TOO_SHORT', 'NOT_A_JD'] as const;

export function JobStep({ wizard }: { wizard: Wizard }) {
  const { t } = useTranslation('wizard');
  const { api } = useServices();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<'file' | 'check' | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const picker = useRef<HTMLInputElement>(null);

  const refuse = (message: string) => {
    setError(message);
    box.current?.focus();
  };

  async function read(file: File) {
    setError(null);
    setBusy('file');
    try {
      wizard.setJd((await api.extractJd(file)).text);
      box.current?.focus();
    } catch (cause) {
      refuse(errorText(cause));
    } finally {
      setBusy(null);
    }
  }

  async function next() {
    if (busy) return;
    setError(null);
    if (wizard.jd.trim().length < MIN_JD) return refuse(t('job.short', { count: MIN_JD }));
    setBusy('check');
    try {
      const result = await api.checkJd(wizard.jd);
      const reason = REASONS.find((r) => r === result.reason);
      if (!result.valid) return refuse(reason ? t(`job.reason.${reason}`) : (result.message ?? t('job.reason.NOT_A_JD')));
      wizard.next();
    } catch (cause) {
      refuse(errorText(cause));
    } finally {
      setBusy(null);
    }
  }

  return (
    <>
      <Field label={t('job.label')} hint={t('job.hint', { count: wizard.jd.length })} error={error ?? undefined}>
        {(p) => (
          <Textarea {...p} ref={box} rows={11} value={wizard.jd} className={hasBengali(wizard.jd) ? 'font-bn' : undefined} onChange={(e) => wizard.setJd(e.target.value)} />
        )}
      </Field>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="secondary" loading={busy === 'file'} onClick={() => picker.current?.click()}>{t('job.upload')}</Button>
        <input
          ref={picker}
          type="file"
          aria-label={t('job.upload')}
          tabIndex={-1}
          className="sr-only"
          accept=".pdf,.docx,.txt"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = '';
            if (file) void read(file);
          }}
        />
        <span className="text-sm text-muted">{t('job.types')}</span>
      </div>
      <Button size="lg" className="self-end" loading={busy === 'check'} onClick={() => void next()}>{t('next')}</Button>
    </>
  );
}
