import { useEffect, useState } from 'react';
import { useServices } from '../app/context.ts';
import { connectionOf, initialProgress, reduceProgress } from './jobProgress.ts';
import { openJobStream } from './jobStream.ts';

/** Live progress of a job. With no jobId nothing is opened. */
export function useJobProgress(jobId: string | null) {
  const { getToken, apiUrl, fetchImpl } = useServices();
  const [state, setState] = useState({ jobId, progress: initialProgress, connection: 'live' as string });
  // A new job starts clean in the same render, so no old progress is ever shown for it.
  if (state.jobId !== jobId) setState({ jobId, progress: initialProgress, connection: 'live' });

  useEffect(() => {
    if (!jobId) return undefined;
    const stream = openJobStream({
      jobId,
      getToken,
      baseUrl: apiUrl,
      fetchImpl,
      onEvent: (event) =>
        setState((s) => (s.jobId === jobId ? { ...s, progress: reduceProgress(s.progress, event) } : s)),
      onState: (next) => {
        if (next !== 'closed') setState((s) => ({ ...s, connection: connectionOf(next) }));
      },
    });
    return () => stream.close();
  }, [jobId, getToken, apiUrl, fetchImpl]);

  return { ...state.progress, connection: state.connection };
}
