import { useCallback, useState, type ReactNode } from 'react';
import { AnnounceContext, type Urgency } from './announce.ts';

/** One pair of live regions for the whole app, so messages are spoken even as screens change. */
export function Announcer({ children }: { children: ReactNode }) {
  const [said, setSaid] = useState({ polite: '', assertive: '' });
  const announce = useCallback((text: string, urgency: Urgency = 'polite') => setSaid((s) => ({ ...s, [urgency]: text })), []);
  return (
    <AnnounceContext value={announce}>
      {children}
      <div className="sr-only" aria-live="polite" data-testid="announce-polite">{said.polite}</div>
      <div className="sr-only" aria-live="assertive" data-testid="announce-assertive">{said.assertive}</div>
    </AnnounceContext>
  );
}
