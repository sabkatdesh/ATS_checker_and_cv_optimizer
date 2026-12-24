import { act, renderHook, waitFor } from '@testing-library/react';
import { createElement, useState, type ReactNode } from 'react';
import { ServicesContext } from '../app/context';
import { AuthContext } from '../auth/auth';
import { openJobStream, type JobEventRaw } from './jobStream';
import { useJobProgress } from './useJobProgress';

const sse = (events: JobEventRaw[]) =>
  new Response(events.map((e) => `id: ${e.seq}\nevent: ${e.type}\ndata: ${JSON.stringify(e.data)}\n\n`).join(''));
const json = (body: unknown) => new Response(JSON.stringify(body));
const stage = (seq: number): JobEventRaw => ({ seq, type: 'stage', data: { stage: 'rewrite' } });
const done: JobEventRaw = { seq: 9, type: 'done', data: {} };

function follow(polls: unknown[]) {
  const seen: JobEventRaw[] = [];
  const states: string[] = [];
  let asked = 0;
  const fetchImpl = (async (url: string) => {
    if (url.endsWith('/events')) return sse([stage(1)]);
    return json(polls[Math.min(asked++, polls.length - 1)]);
  }) as typeof fetch;
  openJobStream({ jobId: 'j', getToken: async () => 't', fetchImpl, sleep: async () => {}, onEvent: (e) => seen.push(e), onState: (s) => states.push(s) });
  return { seen, states, polls: () => asked };
}

it('sees the final event that is stored after the status flips', async () => {
  const late = { status: 'cancelled', events: [] };
  const t = follow([late, late, { status: 'cancelled', events: [{ seq: 2, type: 'cancelled', data: {} }] }]);
  await waitFor(() => expect(t.seen.at(-1)?.type).toBe('cancelled'));
  expect(t.states.at(-1)).toBe('closed');
});

it('closes an ended job with no final event after the grace period', async () => {
  const t = follow([{ status: 'failed', events: [] }]);
  await waitFor(() => expect(t.states.at(-1)).toBe('closed'));
  expect(t.polls()).toBe(11);
});

it('reopens after a new sign-in from the last event, never going backwards', async () => {
  const asked: (string | null)[] = [];
  let session: 'first' | 'lost' | 'again' = 'first';
  const fetchImpl = (async (url: string, init?: RequestInit) => {
    if (session === 'lost') return new Response('', { status: 401 });
    if (!url.endsWith('/events')) return json({ status: 'running', events: [] });
    asked.push(new Headers(init?.headers).get('last-event-id'));
    if (session === 'again') return sse([done]);
    session = 'lost';
    return sse([{ seq: 1, type: 'progress', data: { stage: 'rewrite', pct: 70 } }]);
  }) as typeof fetch;
  const services = { getToken: async () => 't', apiUrl: 'http://api.test', fetchImpl } as never;
  let signIn: (status: string) => void = () => {};
  const Wrapper = ({ children }: { children: ReactNode }) => {
    const [status, setStatus] = useState('signed-in');
    signIn = setStatus;
    return createElement(
      ServicesContext.Provider,
      { value: services },
      createElement(AuthContext.Provider, { value: { status, userId: 'u' } as never }, children),
    );
  };
  const view = renderHook(() => useJobProgress('j'), { wrapper: Wrapper });
  await waitFor(() => expect(view.result.current.pct).toBe(70));

  await waitFor(() => expect(view.result.current.connection).toBe('offline'), { timeout: 4000 });
  act(() => signIn('expired'));
  session = 'again';
  act(() => signIn('signed-in'));

  await waitFor(() => expect(view.result.current.status).toBe('succeeded'));
  expect(asked.at(-1)).toBe('1');
});

it('ignores an event whose data is not the expected shape', async () => {
  const fetchImpl = (async (url: string) =>
    url.endsWith('/events')
      ? sse([{ seq: 1, type: 'progress', data: { pct: 'lots' } }, { seq: 2, type: 'done', data: {} }])
      : json({ status: 'running', events: [] })) as typeof fetch;
  const services = { getToken: async () => 't', apiUrl: '', fetchImpl } as never;
  const wrapper = ({ children }: { children: ReactNode }) =>
    createElement(ServicesContext.Provider, { value: services }, createElement(AuthContext.Provider, { value: { status: 'signed-in' } as never }, children));
  const view = renderHook(() => useJobProgress('j'), { wrapper });
  await waitFor(() => expect(view.result.current.status).toBe('succeeded'));
  expect(view.result.current.events).toHaveLength(1);
});
