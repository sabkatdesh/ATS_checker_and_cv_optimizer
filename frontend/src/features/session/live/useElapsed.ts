import { useEffect, useState } from 'react';

const SLOW_AFTER_MS = 45_000;

/** Seconds since the run started, and whether nothing has been heard for a while. */
export function useElapsed(since: string | null | undefined, events: number) {
  const [now, setNow] = useState(() => Date.now());
  const [heard, setHeard] = useState(() => ({ events, at: Date.now() }));
  if (heard.events !== events) setHeard({ events, at: now });
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const started = since ? Date.parse(since) : heard.at;
  return { seconds: Math.max(0, Math.round((now - started) / 1000)), slow: now - heard.at > SLOW_AFTER_MS };
}
