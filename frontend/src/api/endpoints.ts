import * as z from 'zod';
import type { ApiClient, RequestOptions } from './client.ts';
import * as c from './contract.ts';
import { ApiError, type ApiResult } from './errors.ts';

export function createApi(client: ApiClient) {
  const get = <T>(path: string, schema: z.ZodType<T>, more?: Partial<RequestOptions<T>>) =>
    client.request({ method: 'GET', path, schema, ...more }).then((r) => r.data);
  const post = <T>(path: string, schema: z.ZodType<T>, body?: unknown, more?: Partial<RequestOptions<T>>) =>
    client.request({ method: 'POST', path, schema, body, ...more });
  const data = <T>(promise: Promise<{ data: T }>) => promise.then((r) => r.data);
  const once = { idempotent: true };

  return {
    getProfile: () => get('/profile', c.profileResponse).then((r) => r.profile),
    saveProfile: (body: unknown) => data(post('/profile', c.message, body)),
    importCv: (cv_text: string) => post('/profile/import-cv', c.jobStarted, { cv_text }, once),
    getImportResult: (jobId: string) =>
      client.request({ method: 'GET', path: `/profile/import/${jobId}/result`, schema: c.importResult }),

    getSessions: () => get('/sessions', c.sessionList).then((r) => r.sessions),
    startSession: (body: Record<string, unknown>) => data(post('/sessions/start', c.sessionStarted, body, once)),
    getStatus: (threadId: string) => get(`/sessions/${encodeURIComponent(threadId)}/status`, c.sessionState),
    reply: (threadId: string, body: { answers: Record<string, string> } | { skipped: true } | { user_qna: string }) =>
      data(post(`/sessions/${encodeURIComponent(threadId)}/reply`, c.resumed, body, once)),
    coverLetterOptions: (threadId: string, tone: string, length: string) =>
      data(post(`/sessions/${encodeURIComponent(threadId)}/cover-letter-options`, c.resumed, { tone, length }, once)),
    saveCoverLetter: (threadId: string, text: string) =>
      data(post(`/sessions/${encodeURIComponent(threadId)}/cover-letter`, c.message, { text })),
    cancelJob: (jobId: string) => post(`/jobs/${encodeURIComponent(jobId)}/cancel`, c.jobCancel, undefined, once),
    cancelSession: (threadId: string) =>
      post(`/sessions/${encodeURIComponent(threadId)}/cancel`, c.sessionCancel, undefined, once),

    getTemplates: () => get('/templates', c.templateList, { anonymous: true }).then((r) => r.templates),
    getBalance: () => get('/billing/balance', c.balance),
    getLedger: (cursor?: string | null) =>
      get(`/billing/ledger${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ''}`, c.ledger),
    getQuote: ({ templateId, coverLetter }: { templateId?: string; coverLetter: boolean }) => {
      const query = new URLSearchParams({ cover_letter: String(coverLetter) });
      if (templateId) query.set('template_id', templateId);
      return get(`/billing/price-quote?${query}`, c.quote);
    },
    claimBonus: (deviceId: string) =>
      data(post('/billing/claim-signup-bonus', c.bonus, undefined, { ...once, headers: { 'X-Device-Id': deviceId } })),
  };
}

export type Api = ReturnType<typeof createApi>;

/** For the job helpers, which work on { ok, status, data } rather than exceptions. */
export async function asResult<T>(promise: Promise<{ data: T; status: number }>): Promise<ApiResult> {
  try {
    const { data, status } = await promise;
    return { ok: true, status, data: data as Record<string, unknown> };
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    return {
      ok: false,
      status: error.status,
      data: { code: error.code, detail: error.detail, retry_after: error.retryAfter, ...error.extras },
    };
  }
}
