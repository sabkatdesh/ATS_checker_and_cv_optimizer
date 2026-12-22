import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { ApiError } from '../../api/errors';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';
import { createActiveRunStore, jobIdFrom } from '../../jobs/activeRun';
import { useJobProgress } from '../../jobs/useJobProgress';

const activeRun = createActiveRunStore();
const POLL_MS = 3500;
const SLOW_AFTER_MS = 5 * 60_000;
const SLOW_MS = 30_000;
const DONE = ['complete', 'error', 'cancelled', 'expired', 'ineligible'];

/** One run: the status poll is the truth, the event stream makes it live. */
export function useSessionRun(threadId: string, knownJobId: string | null) {
  const { api } = useServices();
  const { userId, status: auth } = useAuth();
  const queries = useQueryClient();
  const [since] = useState(() => Date.now());
  const session = useQuery({
    queryKey: ['session', userId, threadId],
    queryFn: () => api.getStatus(threadId),
    enabled: !!userId && auth === 'signed-in',
    refetchInterval: (query) => {
      if (query.state.error instanceof ApiError && query.state.error.kind === 'auth') return false;
      if (query.state.data && DONE.includes(query.state.data.status)) return false;
      return Date.now() - since > SLOW_AFTER_MS ? SLOW_MS : POLL_MS;
    },
  });
  const status = session.data?.status;
  const finished = !!status && DONE.includes(status);
  const jobId = jobIdFrom(knownJobId, session.data);
  // A run that was already finished needs no stream. One watched live keeps it: the status
  // flips before the last event, and that event carries the refund.
  const [watched, setWatched] = useState<string | null>(null);
  if (status && !finished && jobId !== watched) setWatched(jobId);
  const progress = useJobProgress(finished ? watched : jobId);

  const events = progress.events.length;
  const last = progress.events.at(-1)?.type;
  const { refetch } = session;
  useEffect(() => {
    if (last === 'done' || last === 'error' || last === 'cancelled' || last === 'question') void refetch();
  }, [events, last, refetch]);

  const seen = useRef(false);
  useEffect(() => {
    if (!finished || seen.current) return;
    seen.current = true;
    if (userId) activeRun.clear(userId, threadId);
    void queries.invalidateQueries({ queryKey: ['balance'] });
    void queries.invalidateQueries({ queryKey: ['sessions'] });
  }, [finished, userId, threadId, queries]);

  return { session, progress, jobId };
}
