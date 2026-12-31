import * as z from 'zod';
import { createApiClient } from './client';
import { ApiError, errorText } from './errors';

const json = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json', ...headers } });

function setup(...responses: (Response | Error)[]) {
  const calls: { url: string; headers: Record<string, string> }[] = [];
  const tokens: boolean[] = [];
  const onAuthLost = vi.fn();
  const client = createApiClient({
    baseUrl: 'http://api.test',
    getToken: async (o) => {
      tokens.push(!!o?.forceRefresh);
      return o?.forceRefresh ? 'fresh' : 'stale';
    },
    onAuthLost,
    sleep: async () => {},
    fetchImpl: (async (url: string, init: RequestInit) => {
      calls.push({ url, headers: init.headers as Record<string, string> });
      const next = responses.shift();
      if (next instanceof Error) throw next;
      return next!;
    }) as typeof fetch,
  });
  return { client, calls, tokens, onAuthLost };
}

const get = { method: 'GET' as const, path: '/x', schema: z.object({ name: z.string() }) };
const fail = async (promise: Promise<unknown>) => (await promise.catch((e: unknown) => e)) as ApiError;

it('returns parsed data with a bearer token', async () => {
  const t = setup(json(200, { name: 'a', extra: 1 }));
  expect((await t.client.request(get)).data).toEqual({ name: 'a' });
  expect(t.calls[0]!.headers.Authorization).toBe('Bearer stale');
});

it('reads code, request_id and retry_after from problem+json', async () => {
  const t = setup(json(429, { code: 'RATE_LIMITED', detail: 'slow down', retry_after: 30, request_id: 'r1' }));
  expect(await fail(t.client.request(get))).toMatchObject({
    kind: 'problem', status: 429, code: 'RATE_LIMITED', retryAfter: 30, requestId: 'r1',
  });
});

it('reads a plain string detail and hides a 422 validation list', async () => {
  const t = setup(json(400, { detail: 'Profile missing' }), json(422, { detail: [{ loc: ['SECRET-CV'] }] }));
  expect((await fail(t.client.request(get))).detail).toBe('Profile missing');
  const hidden = await fail(t.client.request(get));
  expect(hidden.detail).toBeNull();
  expect(errorText(hidden)).not.toContain('SECRET-CV');
});

it('uses X-Request-ID when the body has none', async () => {
  const t = setup(json(500, {}, { 'x-request-id': 'r2' }));
  expect((await fail(t.client.request(get))).requestId).toBe('r2');
});

it('refreshes once on 401 and succeeds', async () => {
  const t = setup(json(401, { detail: 'expired' }), json(200, { name: 'a' }));
  await t.client.request(get);
  expect(t.tokens).toEqual([false, true]);
  expect(t.onAuthLost).not.toHaveBeenCalled();
});

it('reports lost sign-in after a second 401', async () => {
  const t = setup(json(401, {}), json(401, {}));
  expect((await fail(t.client.request(get))).kind).toBe('auth');
  expect(t.onAuthLost).toHaveBeenCalledTimes(1);
});

it('names an offline fetch a network error', async () => {
  const t = setup(new TypeError('failed to fetch'));
  expect(await fail(t.client.request(get))).toMatchObject({ kind: 'network', status: 0 });
});

it('times out a hanging request', async () => {
  const client = createApiClient({
    baseUrl: '', getToken: async () => 't', onAuthLost: () => {},
    fetchImpl: ((_: string, init: RequestInit) =>
      new Promise((_, reject) =>
        init.signal!.addEventListener('abort', () => reject(new DOMException('', 'AbortError'))),
      )) as typeof fetch,
  });
  expect((await fail(client.request({ ...get, timeoutMs: 5 }))).kind).toBe('timeout');
});

it('never puts response values in a contract error', async () => {
  const t = setup(json(200, { name: 42, secret: 'SECRET-CV' }));
  const error = await fail(t.client.request(get));
  expect(error.kind).toBe('contract');
  expect(error.message).toContain('name');
  expect(error.message).not.toContain('SECRET-CV');
});

it('reuses the idempotency key for a retry and changes it for a new body', async () => {
  const t = setup(new TypeError('x'), json(200, { name: 'a' }), json(200, { name: 'a' }));
  const post = { ...get, method: 'POST' as const, idempotent: true };
  await fail(t.client.request({ ...post, body: { a: 1 } }));
  await t.client.request({ ...post, body: { a: 1 } });
  await t.client.request({ ...post, body: { a: 2 } });
  const [first, retry, changed] = t.calls.map((c) => c.headers['Idempotency-Key']);
  expect(retry).toBe(first);
  expect(changed).not.toBe(first);
});

it.each([
  'INSUFFICIENT_CREDITS', 'PRICE_CHANGED', 'DAILY_LIMIT_REACHED', 'IDEMPOTENCY_IN_PROGRESS',
  'CONCURRENCY_LIMIT', 'RATE_LIMITED', 'PROFILE_INCOMPLETE', 'TEMPLATE_UNKNOWN', 'QUEUE_UNAVAILABLE',
  'JOB_NOT_FOUND', 'JOB_NOT_CANCELLABLE', 'SESSION_NOT_AWAITING_INPUT', 'SESSION_NOT_FINISHED',
  'RERENDER_UNAVAILABLE', 'RENDER_FAILED', 'EMAIL_NOT_VERIFIED', 'BONUS_UNAVAILABLE',
  'IMPORT_RESULT_GONE', 'IMPORT_CANCELLED', 'CV_IMPORT_FAILED', 'CONTENT_REFUSED',
  'DB_UNAVAILABLE', 'AUTH_UNAVAILABLE', 'IDEMPOTENCY_MISMATCH', 'PAYLOAD_TOO_LARGE', 'INTERNAL_ERROR',
  'GENERATION_PAUSED',
])('%s has its own English message', (code) => {
  const error = new ApiError({
    kind: 'problem', status: 400, code,
    extras: { credits_required: 8, credits_available: 1, price: 10, retry_after: 90 },
  });
  const text = errorText(error, 'FALLBACK');
  expect(text).not.toBe('FALLBACK');
  expect(text).not.toContain('{');
});
