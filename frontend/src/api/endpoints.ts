import * as z from 'zod';
import * as a from './adminContract.ts';
import type { ApiClient, RequestOptions } from './client.ts';
import * as c from './contract.ts';
import * as r from './resultContract.ts';
import { ApiError, type ApiResult } from './errors.ts';

export function createApi(client: ApiClient) {
  const get = <T>(path: string, schema: z.ZodType<T>, more?: Partial<RequestOptions<T>>) =>
    client.request({ method: 'GET', path, schema, ...more }).then((r) => r.data);
  const post = <T>(path: string, schema: z.ZodType<T>, body?: unknown, more?: Partial<RequestOptions<T>>) =>
    client.request({ method: 'POST', path, schema, body, ...more });
  const data = <T>(promise: Promise<{ data: T }>) => promise.then((r) => r.data);
  const once = { idempotent: true };
  const at = (threadId: string, rest: string) => `/sessions/${encodeURIComponent(threadId)}${rest}`;

  return {
    /** A path the API serves (a template thumbnail) as a URL the page can load. */
    assetUrl: (path: string) => (/^https?:|^data:/.test(path) ? path : `${client.baseUrl}${path}`),
    adminCosts: () => get('/admin/costs?days=30', a.adminCosts),
    adminSetGeneration: (enabled: boolean) => data(post('/admin/generation', a.adminGeneration, { enabled })),
    adminBonuses: () => get('/admin/bonuses', a.adminBonuses),
    adminApprove: (ids: string[]) => data(post('/admin/bonuses/approve', a.adminApproved, { user_ids: ids })),
    getAccount: () => get('/account', c.account),
    acceptTerms: (version: string) => data(post('/account/accept-terms', c.termsAccepted, { version, over_18: true })),
    deleteAccount: () => data(post('/account/delete', c.deletion)),
    keepAccount: () => data(post('/account/delete/cancel', c.deletion)),
    exportData: () => data(post('/account/export', c.exportLink)),
    getProfile: () => get('/profile', c.profileResponse).then((r) => r.profile),
    saveProfile: (body: unknown) => data(post('/profile', c.message, body)),
    importCv: (cv_text: string) => post('/profile/import-cv', c.jobStarted, { cv_text }, once),
    getImportResult: (jobId: string) =>
      client.request({ method: 'GET', path: `/profile/import/${jobId}/result`, schema: c.importResult }),

    getSessions: () => get('/sessions', c.sessionList).then((r) => r.sessions),
    getSessionPage: (cursor?: string | null) =>
      get(`/sessions?limit=20${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`, c.sessionList),

    checkJd: (text: string) => data(post('/jd/check', r.jdCheck, { text })),
    extractJd: (file: File) => {
      const form = new FormData();
      form.append('file', file);
      return data(post('/jd/extract', r.jdFile, form));
    },
    getResult: (threadId: string) => get(at(threadId, '/result'), r.result),
    saveReview: (threadId: string, body: { rev: number; lines?: Record<string, unknown>; claims?: Record<string, string | null> }) =>
      client.request({ method: 'PATCH', path: at(threadId, '/review'), schema: r.result, body }).then((x) => x.data),
    getDownload: (threadId: string, kind: 'cv' | 'cover_letter') => get(at(threadId, `/download?kind=${kind}`), r.download),
    generateLetter: (threadId: string, body: { tone: string; length: string; quoted_price: number }) =>
      data(post(at(threadId, '/cover-letter/generate'), r.letterOrder, body, once)),
    getJob: (jobId: string) => get(`/jobs/${encodeURIComponent(jobId)}`, c.jobState),
    startSession: (body: Record<string, unknown>, key?: string) =>
      data(post('/sessions/start', c.sessionStarted, body, { ...once, ...(key ? { headers: { 'Idempotency-Key': key } } : {}) })),
    getStatus: (threadId: string) => get(`/sessions/${encodeURIComponent(threadId)}/status`, c.sessionState),
    reply: (threadId: string, body: { answers: Record<string, string> } | { skipped: true } | { user_qna: string }) =>
      data(post(`/sessions/${encodeURIComponent(threadId)}/reply`, c.resumed, body, once)),
    coverLetterOptions: (threadId: string, tone: string, length: string) =>
      data(post(`/sessions/${encodeURIComponent(threadId)}/cover-letter-options`, c.resumed, { tone, length }, once)),
    saveCoverLetter: (threadId: string, text: string) =>
      data(post(at(threadId, '/cover-letter'), r.letterSaved, { text })),
    checkLetter: (threadId: string) => get(at(threadId, '/cover-letter/check'), r.letterCheck),
    confirmLetter: (threadId: string, ids: string[]) => data(post(at(threadId, '/cover-letter/confirm'), r.letterCheck, { ids })),
    cancelJob: (jobId: string) => post(`/jobs/${encodeURIComponent(jobId)}/cancel`, c.jobCancel, undefined, once),
    cancelSession: (threadId: string) =>
      post(`/sessions/${encodeURIComponent(threadId)}/cancel`, c.sessionCancel, undefined, once),

    previewSession: (threadId: string, body: { template_id: string; accent?: string; locale?: string }, signal?: AbortSignal) =>
      data(post(`/sessions/${encodeURIComponent(threadId)}/preview`, c.preview, body, { signal })),
    switchTemplate: (threadId: string, templateId: string, look: { accent?: string; locale?: string } = {}) =>
      data(post(at(threadId, '/template'), c.switchResult, { template_id: templateId, ...look }, once)),

    getPhoto: () =>
      client.request({ method: 'GET', path: '/profile/photo', schema: c.photoInfo })
        .then((r) => r.data)
        .catch((error: unknown) => {
          if (error instanceof ApiError && error.status === 404) return null;
          throw error;
        }),
    uploadPhoto: (file: File, crop?: { x: number; y: number; w: number; h: number }) => {
      const form = new FormData();
      form.append('file', file);
      if (crop) for (const [key, value] of Object.entries(crop)) form.append(`crop_${key}`, String(value));
      return data(post('/profile/photo', c.photoInfo, form));
    },
    deletePhoto: () => client.request({ method: 'DELETE', path: '/profile/photo', schema: z.looseObject({}) }).then(() => undefined),

    getTemplates: () => get('/templates', c.templateList, { anonymous: true }).then((r) => r.templates),
    getBalance: () => get('/billing/balance', c.balance),
    getLedger: (cursor?: string | null) =>
      get(`/billing/ledger${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ''}`, c.ledger),
    getQuote: ({ templateId, coverLetter, deepTailoring }: { templateId?: string; coverLetter: boolean; deepTailoring?: boolean }) => {
      const query = new URLSearchParams({ cover_letter: String(coverLetter) });
      if (deepTailoring) query.set('deep_tailoring', 'true');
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
