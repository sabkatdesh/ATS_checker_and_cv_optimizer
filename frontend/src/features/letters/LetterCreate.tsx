import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SessionState } from '../../api/contract';
import { errorText } from '../../api/errors';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';
import { Button } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Select } from '../../components/ui/input';
import { Card } from '../../components/ui/misc';
import { Progress } from '../../components/ui/progress';
import { useJobProgress } from '../../jobs/useJobProgress';
import { StopDialog } from '../session/live/StopDialog';

const ACTIVE = ['queued', 'running', 'cancelling'];
const ENDED = ['done', 'error', 'cancelled'];
const POLL_MS = 3500;

/** Order a letter for a finished CV, and follow it until it arrives. */
export function LetterCreate({ session }: { session: SessionState }) {
  const { t } = useTranslation('letter');
  const { api } = useServices();
  const { userId } = useAuth();
  const queries = useQueryClient();
  const id = session.thread_id;
  const [tone, setTone] = useState('formal');
  const [length, setLength] = useState('short');
  const [ordered, setOrdered] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const sent = useRef(false);
  // The server prices a letter; the same figure is in any quote that includes one.
  const quote = useQuery({ queryKey: ['quote', 'letter'], queryFn: () => api.getQuote({ coverLetter: true }) });
  const price = quote.data?.breakdown.cover_letter;

  const job = session.letter_job;
  const writing = job && ACTIVE.includes(job.status) ? job.id : job && job.id === ordered ? null : ordered;
  const progress = useJobProgress(writing);
  const last = progress.events.at(-1)?.type;

  useEffect(() => {
    if (!writing) return undefined;
    const refresh = () => {
      void queries.invalidateQueries({ queryKey: ['session', userId, id] });
      void queries.invalidateQueries({ queryKey: ['result'] });
      void queries.invalidateQueries({ queryKey: ['balance'] });
    };
    if (last && ENDED.includes(last)) refresh();
    const timer = setInterval(refresh, POLL_MS);
    return () => clearInterval(timer);
  }, [writing, last, userId, id, queries]);

  async function order() {
    if (sent.current || price == null) return;
    sent.current = true;
    setBusy(true);
    setFailure(null);
    try {
      const made = await api.generateLetter(id, { tone, length, quoted_price: price });
      setOrdered(made.job_id);
    } catch (error) {
      setFailure(errorText(error));
      void quote.refetch();
    }
    await queries.invalidateQueries({ queryKey: ['session', userId, id] });
    void queries.invalidateQueries({ queryKey: ['balance'] });
    sent.current = false;
    setBusy(false);
  }

  async function stop() {
    setAsking(false);
    if (!writing) return;
    try {
      await api.cancelJob(writing);
    } catch (error) {
      setFailure(errorText(error));
    }
    await queries.invalidateQueries({ queryKey: ['session', userId, id] });
    void queries.invalidateQueries({ queryKey: ['balance'] });
  }

  if (writing) {
    return (
      <Card className="flex flex-col items-start gap-3">
        <p role="status" className="m-0 text-xl font-semibold">{t('writing')}</p>
        <div className="w-full max-w-sm">
          <Progress value={progress.pct} label={t('writing')} />
        </div>
        <Button variant="secondary" onClick={() => setAsking(true)}>{t('stop')}</Button>
        <StopDialog jobId={writing} title={t('stopTitle')} open={asking} onClose={() => setAsking(false)} onStop={() => void stop()} />
      </Card>
    );
  }

  const returned = job && job.status !== 'succeeded' ? (job.refund?.released ?? 0) : 0;
  return (
    <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); void order(); }}>
      {job?.status === 'failed' && <p className="m-0 font-semibold">{t('failed')}</p>}
      {returned > 0 && <p role="status" className="m-0 font-semibold">{t('returned', { count: returned })}</p>}
      <h2 className="m-0 text-xl font-semibold">{t('create.title')}</h2>
      <p className="m-0 text-muted">{t('create.text')}</p>
      <Field label={t('create.tone')}>
        {(p) => (
          <Select {...p} value={tone} onChange={(e) => setTone(e.target.value)}>
            <option value="formal">{t('create.formal')}</option>
            <option value="conversational">{t('create.conversational')}</option>
          </Select>
        )}
      </Field>
      <Field label={t('create.length')}>
        {(p) => (
          <Select {...p} value={length} onChange={(e) => setLength(e.target.value)}>
            <option value="short">{t('create.short')}</option>
            <option value="standard">{t('create.standard')}</option>
          </Select>
        )}
      </Field>
      {price != null && <p className="m-0 font-semibold">{t('create.price', { count: price })}</p>}
      {failure && <p role="alert" className="m-0 font-semibold text-danger">{failure}</p>}
      <Button type="submit" size="lg" loading={busy} disabled={price == null}>{t('create.write')}</Button>
    </form>
  );
}
