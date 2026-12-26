import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { ApiError } from '../../api/errors';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';
import { createActiveRunStore } from '../../jobs/activeRun';
import { startKey } from './startKey';
import type { Wizard } from './useWizard';

const activeRun = createActiveRunStore();
const LIVE = ['running', 'awaiting_hitl', 'awaiting_cover_letter_options'];
const lost = (error: unknown) => error instanceof ApiError && (error.kind === 'network' || error.kind === 'timeout');

/** The price on screen and the one press that pays it. */
export function useStart(wizard: Wizard) {
  const { api } = useServices();
  const { userId } = useAuth();
  const queries = useQueryClient();
  const navigate = useNavigate();
  const { form, jd, setJd } = wizard;
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<unknown>(null);
  const [running, setRunning] = useState<string | null>(null);
  const sending = useRef(false);
  // The newest CV when this form opened, so a tab that presses Start second still makes the same key.
  const atOpen = useRef<Promise<string | null | undefined> | null>(null);
  const newestSession = () => api.getSessions().then((list) => list[0]?.thread_id ?? null);
  useEffect(() => {
    if (userId) atOpen.current ??= newestSession().catch(() => undefined);
  });
  const quote = useQuery({
    queryKey: ['quote', userId, form.picked, form.letter, form.deep],
    queryFn: () => api.getQuote({ templateId: form.picked ?? undefined, coverLetter: form.letter, deepTailoring: form.deep }),
    enabled: !!userId,
  });
  const short = !!quote.data && !quote.data.sufficient;
  // What the cheapest choices would cost, asked for only when these ones do not fit.
  const plain = useQuery({
    queryKey: ['quote', userId, 'classic', false, false],
    queryFn: () => api.getQuote({ templateId: 'classic', coverLetter: false }),
    enabled: !!userId && short,
  });

  function open(threadId: string, jobId?: string) {
    if (userId) activeRun.save(userId, threadId);
    setJd('');
    void queries.invalidateQueries({ queryKey: ['balance'] });
    void queries.invalidateQueries({ queryKey: ['sessions'] });
    void navigate(`/sessions/${threadId}`, { state: { jobId } });
  }

  async function start() {
    // Never charge a price that was not on screen.
    if (sending.current || !quote.data?.sufficient || !userId) return;
    sending.current = true;
    setBusy(true);
    setFailure(null);
    setRunning(null);
    const body = {
      job_description: jd,
      cover_letter: form.letter,
      ...(form.letter ? { cover_letter_tone: form.tone, cover_letter_length: form.length } : {}),
      ...(form.deep ? { deep_tailoring: true } : {}),
      ...(form.picked ? { template_id: form.picked } : {}),
      ...(form.accent ? { accent: form.accent } : {}),
      ...(form.locale ? { locale: form.locale } : {}),
      quoted_price: quote.data.price,
    };
    let newest: string | null | undefined;
    try {
      newest = await newestSession();
      const seen = await atOpen.current;
      const started = await api.startSession(body, await startKey(userId, body, seen === undefined ? newest : seen));
      open(started.thread_id, started.job_id);
    } catch (error) {
      // The answer can be lost after the run was made: look before reporting a failure.
      if (lost(error) && newest !== undefined) {
        const latest = await api.getSessions().then((list) => list[0]?.thread_id, () => undefined);
        if (latest && latest !== newest) return open(latest);
      }
      setFailure(error);
      if (error instanceof ApiError) {
        if (error.code === 'PRICE_CHANGED' || error.code === 'INSUFFICIENT_CREDITS') void quote.refetch();
        if (error.code === 'CONCURRENCY_LIMIT') {
          const list = await api.getSessions().catch(() => []);
          setRunning(list.find((s) => LIVE.includes(s.status))?.thread_id ?? null);
        }
      }
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }

  return { quote, plain: plain.data, start, busy, failure, running };
}
export type Start = ReturnType<typeof useStart>;
