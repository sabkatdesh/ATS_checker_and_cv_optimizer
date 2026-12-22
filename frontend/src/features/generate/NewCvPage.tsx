import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useNavigate } from 'react-router';
import { ApiError, errorText } from '../../api/errors';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';
import { Page } from '../../components/shell/Page';
import { ErrorState } from '../../components/state/QueryState';
import { Button } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Checkbox, Select, Textarea } from '../../components/ui/input';
import { hasBengali } from '../../components/UserText';
import { createActiveRunStore } from '../../jobs/activeRun';
import { TemplatePicker } from './TemplatePicker';
import { loadTemplate, saveTemplate } from './templatePreference';
import { useDraft } from './useDraft';

const activeRun = createActiveRunStore();

export function Component() {
  const { t } = useTranslation('work');
  const { api } = useServices();
  const { userId } = useAuth();
  const queries = useQueryClient();
  const navigate = useNavigate();
  const [jd, setJd] = useDraft();
  const [picked, setPicked] = useState(() => loadTemplate(userId ?? ''));
  const preferred = useQuery({
    queryKey: ['preferred-template', userId],
    queryFn: async () => (await api.getProfile())?.preferred_template ?? null,
    enabled: !!userId,
  });
  // Until one is picked the server applies the profile's own choice, so none is sent.
  const template = picked ?? preferred.data ?? 'classic';
  const [letter, setLetter] = useState(false);
  const [tone, setTone] = useState('formal');
  const [length, setLength] = useState('short');
  const [tooShort, setTooShort] = useState(false);
  const [failure, setFailure] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const sending = useRef(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const quote = useQuery({
    queryKey: ['quote', userId, picked ?? preferred.data ?? null, letter],
    queryFn: () => api.getQuote({ templateId: picked ?? undefined, coverLetter: letter }),
    enabled: !!userId,
  });

  async function start() {
    if (sending.current) return;
    setFailure(null);
    const short = jd.trim().length < 50;
    setTooShort(short);
    if (short) return box.current?.focus();
    // Never charge a price that was not on screen.
    if (!quote.data) return;
    sending.current = true;
    setBusy(true);
    try {
      const started = await api.startSession({
        job_description: jd,
        cover_letter: letter,
        ...(letter ? { cover_letter_tone: tone, cover_letter_length: length } : {}),
        ...(picked ? { template_id: picked } : {}),
        quoted_price: quote.data.price,
      });
      if (userId) activeRun.save(userId, started.thread_id);
      setJd('');
      void queries.invalidateQueries({ queryKey: ['balance'] });
      void queries.invalidateQueries({ queryKey: ['sessions'] });
      void navigate(`/sessions/${started.thread_id}`, { state: { jobId: started.job_id } });
    } catch (error) {
      setFailure(error);
      // The price moved: show the new one, and the next press confirms it.
      if (error instanceof ApiError && error.code === 'PRICE_CHANGED') void quote.refetch();
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }

  const needsProfile = failure instanceof ApiError && failure.code === 'PROFILE_INCOMPLETE';

  return (
    <Page title={t('new.title')}>
      <Field label={t('new.jd')} hint={t('new.jdHint', { count: jd.trim().length })} error={tooShort ? t('new.jdShort') : undefined}>
        {(p) => <Textarea {...p} ref={box} rows={9} value={jd} className={hasBengali(jd) ? 'font-bn' : undefined} onChange={(e) => setJd(e.target.value)} />}
      </Field>
      <TemplatePicker value={template} onChange={(id) => { setPicked(id); saveTemplate(userId ?? '', id); }} />
      <Checkbox label={t('new.letter')} checked={letter} onChange={(e) => setLetter(e.target.checked)} />
      {letter && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t('new.tone')}>
            {(p) => (
              <Select {...p} value={tone} onChange={(e) => setTone(e.target.value)}>
                <option value="formal">{t('new.formal')}</option>
                <option value="conversational">{t('new.conversational')}</option>
              </Select>
            )}
          </Field>
          <Field label={t('new.length')}>
            {(p) => (
              <Select {...p} value={length} onChange={(e) => setLength(e.target.value)}>
                <option value="short">{t('new.short')}</option>
                <option value="standard">{t('new.standard')}</option>
              </Select>
            )}
          </Field>
        </div>
      )}
      {failure != null && (
        <div role="alert" className="font-semibold text-danger">
          <p className="m-0">{errorText(failure)}</p>
          {needsProfile && <Link to="/profile" className="inline-flex min-h-11 items-center text-text">{t('new.profile')}</Link>}
        </div>
      )}
      <Button size="lg" loading={busy} disabled={!quote.data} onClick={() => void start()}>
        {quote.data ? t('new.makeFor', { price: quote.data.price }) : t('new.make')}
      </Button>
      {quote.isError && <ErrorState error={quote.error} onRetry={() => void quote.refetch()} />}
      {quote.data && <p className="m-0 text-muted">{t('new.balance', { count: quote.data.available })}</p>}
    </Page>
  );
}
