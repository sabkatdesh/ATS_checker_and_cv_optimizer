import type { z } from 'zod';
import { ApiError, type ApiResult } from './errors.ts';
import { createIdempotentPoster } from './idempotency.ts';

export type GetToken = (options?: { forceRefresh?: boolean }) => Promise<string | null>;

export interface ApiDeps {
  baseUrl: string;
  getToken: GetToken;
  onAuthLost(): void;
  fetchImpl?: typeof fetch;
  sleep?: (ms: number) => Promise<unknown>;
}

export interface RequestOptions<T> {
  method: 'GET' | 'POST' | 'PATCH' | 'DELETE';
  path: string;
  schema: z.ZodType<T>;
  body?: unknown;
  idempotent?: boolean;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  timeoutMs?: number;
  /** Public routes send no token and never sign anyone out. */
  anonymous?: boolean;
}

const TIMEOUT_MS = 20_000;

interface Reply extends ApiResult {
  requestId: string | null;
}

export function createApiClient(deps: ApiDeps) {
  const fetchImpl = deps.fetchImpl ?? ((...args: Parameters<typeof fetch>) => fetch(...args));

  async function send(o: RequestOptions<unknown>, token: string | null, headers: Record<string, string>): Promise<Reply> {
    const abort = new AbortController();
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      abort.abort();
    }, o.timeoutMs ?? TIMEOUT_MS);
    const cancel = () => abort.abort();
    o.signal?.addEventListener('abort', cancel);
    try {
      const res = await fetchImpl(`${deps.baseUrl}${o.path}`, {
        method: o.method,
        headers: {
          // A FormData body sets its own multipart boundary.
          ...(o.body === undefined || o.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
          ...headers,
          // A caller's own key wins over the one the client would make.
          ...o.headers,
        },
        body: o.body === undefined ? undefined : o.body instanceof FormData ? o.body : JSON.stringify(o.body),
        signal: abort.signal,
      });
      const data: unknown = await res.json().catch(() => ({}));
      return {
        ok: res.ok,
        status: res.status,
        data: (data && typeof data === 'object' ? data : {}) as Record<string, unknown>,
        requestId: res.headers.get('x-request-id'),
      };
    } catch (cause) {
      if (o.signal?.aborted) throw cause;
      throw new ApiError({ kind: timedOut ? 'timeout' : 'network' });
    } finally {
      clearTimeout(timer);
      o.signal?.removeEventListener('abort', cancel);
    }
  }

  // One poster per client: keys outlive a call, so a retry of the same submission reuses its key.
  const pending = new Map<string, { o: RequestOptions<unknown>; requestId: string | null; failure?: unknown }>();
  const post = createIdempotentPoster({
    sleep: deps.sleep,
    send: async (path, token, _body, headers) => {
      const request = pending.get(path)!;
      try {
        const reply = await send(request.o, token || null, headers);
        request.requestId = reply.requestId;
        return reply;
      } catch (error) {
        request.failure = error;
        throw error;
      }
    },
  });

  async function sendOnce(o: RequestOptions<unknown>, token: string | null): Promise<Reply> {
    if (!o.idempotent) return send(o, token, {});
    const request: { o: RequestOptions<unknown>; requestId: string | null; failure?: unknown } = { o, requestId: null };
    pending.set(o.path, request);
    const result = await post(o.path, token ?? '', o.body);
    if (result.status === 0) throw request.failure ?? new ApiError({ kind: 'network' });
    return { ...result, requestId: request.requestId };
  }

  function failure(reply: Reply): ApiError {
    const { detail, code, request_id, retry_after, ...extras } = reply.data;
    return new ApiError({
      kind: typeof code === 'string' ? 'problem' : 'http',
      status: reply.status,
      code: typeof code === 'string' ? code : null,
      detail: typeof detail === 'string' ? detail : null,
      requestId: typeof request_id === 'string' ? request_id : reply.requestId,
      retryAfter: typeof retry_after === 'number' ? retry_after : null,
      extras,
    });
  }

  return {
    baseUrl: deps.baseUrl,
    async request<T>(o: RequestOptions<T>): Promise<{ data: T; status: number }> {
      let token = o.anonymous ? null : await deps.getToken();
      let reply = await sendOnce(o, token);
      if (reply.status === 401 && !o.anonymous) {
        token = await deps.getToken({ forceRefresh: true });
        reply = await sendOnce(o, token);
        if (reply.status === 401) {
          deps.onAuthLost();
          throw new ApiError({ kind: 'auth', status: 401 });
        }
      }
      if (!reply.ok) throw failure(reply);
      const parsed = o.schema.safeParse(reply.data);
      if (!parsed.success) {
        // Paths only: a response can carry CV text.
        const paths = parsed.error.issues.map((issue) => issue.path.join('.') || '(root)').join(', ');
        throw new ApiError({ kind: 'contract', status: reply.status, message: `Unexpected response: ${paths}` });
      }
      return { data: parsed.data, status: reply.status };
    },
  };
}

export type ApiClient = ReturnType<typeof createApiClient>;
