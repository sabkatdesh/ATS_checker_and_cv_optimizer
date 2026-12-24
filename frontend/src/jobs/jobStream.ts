// Live progress of one job: a fetch-based SSE reader (EventSource cannot send an Authorization
// header) with a reconnecting stream and a polling fallback.
import type { GetToken } from '../api/client.ts';
import { createSseParser, type SseFrame } from './sseParser.ts';

export { createSseParser };

const BACKOFF_MS = [1000, 2000, 4000, 8000];
const POLL_MS = 4000;
const POLL_AFTER_FAILURES = 3;
// The status flips before the last event is stored: ask again this often before giving up on it.
const GRACE_POLLS = 10;
const GRACE_MS = 1000;
export const TERMINAL_EVENTS = ['done', 'cancelled', 'error'];
const TERMINAL_STATUSES = ['succeeded', 'failed', 'cancelled', 'expired'];

export interface JobEventRaw {
  seq: number;
  type: string;
  data: Record<string, unknown>;
}
export type StreamState = 'live' | 'reconnecting' | 'polling' | 'auth' | 'notfound' | 'closed';

export interface JobStreamOptions {
  jobId: string;
  getToken: GetToken;
  onEvent: (event: JobEventRaw) => void;
  onState?: (state: StreamState) => void;
  fetchImpl?: typeof fetch;
  sleep?: (ms: number) => Promise<unknown>;
  baseUrl?: string;
  /** The last event already seen, when a stream is opened again for the same job. */
  after?: number;
}

export function openJobStream({
  jobId,
  getToken,
  onEvent,
  onState,
  fetchImpl = (...a) => fetch(...a),
  sleep = (ms) => new Promise((r) => setTimeout(r, ms)),
  baseUrl = import.meta.env?.VITE_API_URL || 'http://localhost:8000',
  after = 0,
}: JobStreamOptions) {
  let closed = false;
  let lastSeq = after;
  let failures = 0;
  let live = false;
  let refreshed = false;
  let polling = false;
  let abort: AbortController | null = null;
  let shown: StreamState | null = null;
  let received = 0;
  // Read through a function: TypeScript cannot see that callbacks change the flag.
  const isClosed = () => closed;

  const state = (s: StreamState) => {
    if (!closed && s !== shown) {
      shown = s;
      onState?.(s);
    }
  };

  function finish(s: StreamState = 'closed') {
    if (closed) return;
    state(s);
    closed = true;
    abort?.abort();
  }

  function emit(event: JobEventRaw) {
    if (closed || !Number.isFinite(event.seq) || event.seq <= lastSeq) return;
    lastSeq = event.seq;
    received += 1;
    onEvent(event);
    if (TERMINAL_EVENTS.includes(event.type)) finish();
  }

  // A fresh token per connect; after a 401 one forced refresh, then `auth` is final.
  async function authed(path: string, extra: { headers?: Record<string, string>; signal?: AbortSignal } = {}) {
    const send = async (token: string | null) =>
      fetchImpl(`${baseUrl}${path}`, {
        ...extra,
        headers: { Authorization: `Bearer ${token}`, ...extra.headers },
      });
    let res = await send(await getToken());
    if (res.status === 401 && !refreshed) {
      refreshed = true;
      res = await send(await getToken({ forceRefresh: true }));
    }
    if (res.status === 401) {
      finish('auth');
      return null;
    }
    if (res.ok) refreshed = false;
    return res;
  }

  function onFrame(frame: SseFrame) {
    if (frame.event == null) return;
    let data: unknown;
    try {
      data = JSON.parse(frame.data);
    } catch {
      return;
    }
    emit({ seq: Number(frame.id), type: frame.event, data: data as Record<string, unknown> });
  }

  async function connect() {
    abort = new AbortController();
    const headers: Record<string, string> = { Accept: 'text/event-stream' };
    if (lastSeq > 0) headers['Last-Event-ID'] = String(lastSeq);
    const res = await authed(`/jobs/${jobId}/events`, { headers, signal: abort.signal });
    if (!res) return 'stop';
    if (res.status === 404) {
      finish('notfound');
      return 'stop';
    }
    if (!res.ok || !res.body) return 'fail';
    live = true;
    const before = received;
    state('live');
    const parser = createSseParser(onFrame);
    const decoder = new TextDecoder();
    const reader = res.body.getReader();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      parser.push(decoder.decode(value, { stream: true }));
      if (isClosed()) break;
    }
    live = false;
    if (received > before) {
      failures = 0;
      return 'ended';
    }
    return 'fail';
  }

  async function poll() {
    for (let tries = 0; !isClosed(); tries += 1) {
      const res = await authed(`/jobs/${jobId}?after_seq=${lastSeq}`);
      if (!res) return;
      if (res.status === 404) return finish('notfound');
      if (!res.ok) return;
      const body = (await res.json().catch(() => null)) as { status?: string; events?: JobEventRaw[] } | null;
      if (!body) return;
      for (const event of body.events ?? []) emit(event);
      if (isClosed() || !TERMINAL_STATUSES.includes(body.status ?? '')) return;
      if (tries >= GRACE_POLLS) return finish();
      await sleep(GRACE_MS);
    }
  }

  async function streamLoop() {
    while (!isClosed()) {
      let outcome = 'fail';
      try {
        outcome = await connect();
      } catch {
        outcome = isClosed() ? 'stop' : 'fail';
      }
      live = false;
      if (isClosed() || outcome === 'stop') return;
      try {
        await poll();
      } catch {
        // The reconnect below retries.
      }
      if (isClosed()) return;
      if (outcome === 'ended') {
        await sleep(BACKOFF_MS[0]!);
        continue;
      }
      failures += 1;
      if (failures < POLL_AFTER_FAILURES) state('reconnecting');
      else if (!polling) {
        polling = true;
        void pollLoop();
      }
      await sleep(BACKOFF_MS[Math.min(failures - 1, BACKOFF_MS.length - 1)]!);
    }
  }

  async function pollLoop() {
    while (!isClosed()) {
      if (!live) {
        state('polling');
        try {
          await poll();
        } catch {
          // The next round retries.
        }
      }
      await sleep(POLL_MS);
    }
  }

  void streamLoop();
  return { close: () => finish('closed') };
}
