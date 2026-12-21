import { createIdempotentPoster } from './lib/idempotency.js'

const BASE = import.meta.env.VITE_API_URL || 'http://localhost:8000'

function headers(token) {
  const h = { 'Content-Type': 'application/json' }
  if (token) h.Authorization = `Bearer ${token}`
  return h
}

async function request(method, path, token, body, extraHeaders) {
  const res = await fetch(`${BASE}${path}`, {
    method,
    headers: { ...headers(token), ...extraHeaders },
    body: body != null ? JSON.stringify(body) : undefined,
  })
  const data = await res.json().catch(() => ({}))
  return { data, status: res.status, ok: res.ok }
}

// Mutating calls that carry an Idempotency-Key; a network failure comes back as status 0.
const post = createIdempotentPoster({
  send: (path, token, body, headers) => request('POST', path, token, body, headers),
})

export const api = {
  getProfile: (token) => request('GET', '/profile', token),
  saveProfile: (token, body) => request('POST', '/profile', token, body),
  // Starts an import job (202 { job_id }); the profile comes from getImportResult, once.
  importCv: (token, cv_text) => post('/profile/import-cv', token, { cv_text }),
  getImportResult: (token, jobId) => request('GET', `/profile/import/${jobId}/result`, token),

  startSession: (token, body) => post('/sessions/start', token, body),
  getStatus: (token, threadId) => request('GET', `/sessions/${threadId}/status`, token),
  replyHitl: (token, threadId, user_qna) =>
    post(`/sessions/${threadId}/reply`, token, { user_qna }),
  submitCoverLetterOptions: (token, threadId, tone, length) =>
    post(`/sessions/${threadId}/cover-letter-options`, token, { tone, length }),
  getJob: (token, jobId, afterSeq) =>
    request('GET', `/jobs/${jobId}${afterSeq != null ? `?after_seq=${afterSeq}` : ''}`, token),
  cancelJob: (token, jobId) => post(`/jobs/${jobId}/cancel`, token),
  cancelSession: (token, threadId) => post(`/sessions/${threadId}/cancel`, token),
  saveCoverLetter: (token, threadId, text) =>
    request('POST', `/sessions/${threadId}/cover-letter`, token, { text }),
  getSessions: (token) => request('GET', '/sessions', token),

  getTemplates: () => request('GET', '/templates', null),

  getSettings: (token) => request('GET', '/settings', token),
  saveSettings: (token, body) => request('POST', '/settings', token, body),

  getBalance: (token) => request('GET', '/billing/balance', token),
  claimSignupBonus: (token, deviceId) =>
    post('/billing/claim-signup-bonus', token, undefined, { 'X-Device-Id': deviceId }),
  // Without templateId the server picks the preferred template, as /sessions/start does.
  getPriceQuote: (token, { templateId, coverLetter }) => {
    const query = new URLSearchParams({ cover_letter: coverLetter })
    if (templateId) query.set('template_id', templateId)
    return request('GET', `/billing/price-quote?${query}`, token)
  },
  getLedger: (token, cursor) =>
    request('GET', `/billing/ledger${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ''}`, token),
}
