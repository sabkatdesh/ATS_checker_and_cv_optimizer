import { useEffect, useRef, useState } from 'react';
import { useServices } from '../app/context.ts';
import { useAuth } from '../auth/auth.ts';
import { connectionOf, initialProgress, reduceProgress } from './jobProgress.ts';
import { openJobStream } from './jobStream.ts';

/** Live progress of a job. With no jobId nothing is opened. */
export function useJobProgress(jobId: string | null) {
  const { getToken, apiUrl, fetchImpl } = useServices();
  const [state, setState] = useState({ jobId, progress: initialProgress, connection: 'live' as string });
  // A new job starts clean in the same render, so no old progress is ever shown for it.
  if (state.jobId !== jobId) setState({ jobId, progress: initialProgress, connection: 'live' });

  // A stream refused for an old login stays closed, so a new sign-in opens another one.
  const signedIn = useAuth().status === 'signed-in';
  const seen = useRef({ jobId, seq: 0 });
  useEffect(() => {
    if (!jobId || !signedIn) return undefined;
    if (seen.current.jobId !== jobId) seen.current = { jobId, seq: 0 };
    const stream = openJobStream({
      jobId,
      after: seen.current.seq,
      getToken,
      baseUrl: apiUrl,
      fetchImpl,
      onEvent: (event) => {
        seen.current = { jobId, seq: event.seq };
        setState((s) => (s.jobId === jobId ? { ...s, progress: reduceProgress(s.progress, event) } : s));
      },
      onState: (next) => {
        if (next !== 'closed') setState((s) => ({ ...s, connection: connectionOf(next) }));
      },
    });
    return () => stream.close();
  }, [jobId, signedIn, getToken, apiUrl, fetchImpl]);

  return { ...state.progress, connection: state.connection };
}
