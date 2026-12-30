import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SessionState } from '../../api/contract';
import { errorText } from '../../api/errors';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';
import { Button } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Textarea } from '../../components/ui/input';
import { hasBengali } from '../../components/UserText';
import { DownloadButton } from '../session/result/DownloadButton';
import { LetterClaims } from './LetterClaims';
import type { LetterDraft } from './useLetterDraft';

const MAX = 6000;

export function LetterEditor({ session, draft, setDraft }: { session: SessionState } & Pick<LetterDraft, 'draft' | 'setDraft'>) {
  const { t } = useTranslation('letter');
  const { api } = useServices();
  const { userId } = useAuth();
  const queries = useQueryClient();
  const id = session.thread_id;
  const stored = session.cover_letter_text ?? '';
  const text = draft ?? stored;
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);

  async function save() {
    setBusy(true);
    setFailure(null);
    setSaved(false);
    try {
      await api.saveCoverLetter(id, text);
      // Coming back must show this text, not the copy read before the save.
      queries.setQueriesData<SessionState>({ queryKey: ['session', userId, id] }, (s) => s && { ...s, cover_letter_text: text });
      void queries.invalidateQueries({ queryKey: ['sessions'] });
      setDraft(null);
      setSaved(true);
    } catch (error) {
      setFailure(errorText(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <Field label={t('label')}>
        {(p) => (
          <Textarea
            {...p}
            rows={16}
            maxLength={MAX}
            lang={hasBengali(text) ? 'bn' : undefined}
            value={text}
            onChange={(e) => {
              setDraft(e.target.value === stored ? null : e.target.value);
              setSaved(false);
            }}
          />
        )}
      </Field>
      <p className="m-0 text-sm text-muted tabular-nums">{t('count', { count: text.length, max: MAX })}</p>
      {saved && <p role="status" className="m-0 font-semibold">{t('saved')}</p>}
      {failure && (
        <p role="alert" className="m-0 font-semibold text-danger">
          {failure} {t('unchanged')}
        </p>
      )}
      <Button size="lg" loading={busy} disabled={!text.trim()} onClick={() => void save()}>{t('save')}</Button>
      {draft !== null && <p className="m-0 text-sm text-muted">{t('saveFirst')}</p>}
      <LetterClaims sessionId={id} text={stored} />
      <DownloadButton sessionId={id} kind="cover_letter" label={t('download')} />
    </div>
  );
}
