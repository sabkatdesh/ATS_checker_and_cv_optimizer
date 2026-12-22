import { useQueryClient } from '@tanstack/react-query';
import type { Session } from '@supabase/supabase-js';
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useServices } from '../app/context';
import { AuthContext, type AuthStatus } from './auth';

const CHANNEL = 'cvo.signout';
const EMPTY = { userId: null as string | null, email: null as string | null, confirmed: false, left: false };

export function AuthProvider({ children }: { children: ReactNode }) {
  const { supabase, onAuthLost } = useServices();
  const queries = useQueryClient();
  const [state, setState] = useState<{ status: AuthStatus } & typeof EMPTY>({ status: 'loading', ...EMPTY });
  const [attempt, setAttempt] = useState(0);
  const user = useRef<string | null>(null);
  // Set only for a sign-out the person asked for, here or in another tab.
  const leaving = useRef(false);

  const apply = useCallback(
    (session: Session | null) => {
      if (session) {
        const changed = user.current !== null && user.current !== session.user.id;
        if (changed) queries.clear();
        else if (user.current !== null) void queries.invalidateQueries();
        user.current = session.user.id;
        leaving.current = false;
        setState({ status: 'signed-in', left: false, userId: session.user.id, email: session.user.email ?? null, confirmed: !!session.user.email_confirmed_at });
      } else if (user.current !== null && !leaving.current) {
        setState((s) => ({ ...s, status: 'expired' }));
      } else {
        if (user.current !== null) queries.clear();
        user.current = null;
        setState({ status: 'signed-out', ...EMPTY, left: leaving.current });
      }
    },
    [queries],
  );

  useEffect(() => {
    let alive = true;
    supabase.auth.getSession().then(
      ({ data, error }) => {
        if (!alive) return;
        if (error && !data.session) setState((s) => ({ ...s, status: 'error' }));
        else apply(data.session);
      },
      () => alive && setState((s) => ({ ...s, status: 'error' })),
    );
    const { data } = supabase.auth.onAuthStateChange((event, session) => {
      // The first event repeats getSession above.
      if (alive && event !== 'INITIAL_SESSION') apply(session);
    });
    return () => {
      alive = false;
      data.subscription.unsubscribe();
    };
  }, [supabase, apply, attempt]);

  useEffect(
    () => onAuthLost(() => setState((s) => (s.status === 'signed-in' ? { ...s, status: 'expired' } : s))),
    [onAuthLost],
  );

  useEffect(() => {
    if (typeof BroadcastChannel === 'undefined') return undefined;
    const channel = new BroadcastChannel(CHANNEL);
    channel.onmessage = () => {
      leaving.current = true;
    };
    return () => channel.close();
  }, []);

  const signOut = useCallback(async () => {
    leaving.current = true;
    if (typeof BroadcastChannel !== 'undefined') {
      const channel = new BroadcastChannel(CHANNEL);
      channel.postMessage('out');
      channel.close();
    }
    await supabase.auth.signOut({ scope: 'local' });
    apply(null);
  }, [supabase, apply]);

  const retry = useCallback(() => {
    setState((s) => ({ ...s, status: 'loading' }));
    setAttempt((n) => n + 1);
  }, []);

  const value = useMemo(() => ({ ...state, signOut, retry }), [state, signOut, retry]);
  return <AuthContext value={value}>{children}</AuthContext>;
}
