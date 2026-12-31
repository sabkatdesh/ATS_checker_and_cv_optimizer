// A small stand-in for the API and Supabase auth, used by tests, e2e runs and local demos.
// The scenario comes from the sign-in email, so parallel users never share state.
import * as c from '../api/contract.ts';
import * as r from '../api/resultContract.ts';
import { adminRoute, newAdmin } from './adminRoutes.ts';
import { accountRoute, newAccount, type MockAccount } from './accountRoutes.ts';
import { importedCv, bengaliProfile, sampleJd, sampleProfile, templates, TIER_PRICE } from './fixtures.ts';
import { photoRoute, previewRoute, switchRoute, thumbnail, type PhotoRecord } from './templateRoutes.ts';
import { createRuns, type Run } from './runs.ts';
import { jdRoute } from './jdRoutes.ts';
import { LETTER_PRICE, orderLetter } from './letterRoutes.ts';
import { historyPage, pastRuns, waitingRun } from './history.ts';
import { resultRoute } from './resultRoutes.ts';

export interface MockOptions {
  stepMs?: number;
}

interface User {
  id: string;
  email: string;
  profile: Record<string, unknown> | null;
  balance: number;
  ledger: Record<string, unknown>[];
  sessions: Run[];
  claimed: boolean;
  account: MockAccount;
  photo?: PhotoRecord | null;
}

const b64 = (value: unknown) => btoa(JSON.stringify(value)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
const unb64 = (value: string) => JSON.parse(atob(value.replace(/-/g, '+').replace(/_/g, '/')));

export const scenarioOf = (email: string) => email.split('@')[0]!.split('+')[0]!;

export function createMockServer({ stepMs = 900 }: MockOptions = {}) {
  const users = new Map<string, User>();
  const imports = new Map<string, { read: boolean; userId: string; readyAt: number }>();
  const runs = createRuns(stepMs);
  let nextId = 0;
  const confirmedLetters = new Set<string>();
  const admin = newAdmin();
  // The "flagged" scenario has one statement to decide in its letter.
  const flaggedClaims = (scenario: string, runId: string) =>
    scenario === 'flagged' && !confirmedLetters.has(runId) ? [{ id: 'claim-1', sentence: 'I am applying for this role.', kind: 'skill', value: 'role' }] : [];
  const newId = (kind: string) => `${kind}-${++nextId}`;

  function userFor(email: string): User {
    let user = users.get(email);
    if (!user) {
      const scenario = scenarioOf(email);
      const balance = scenario === 'insufficient' ? 3 : 64;
      user = {
        id: `user-${b64(email).slice(0, 24)}`,
        email,
        profile: scenario === 'new' ? null : structuredClone(scenario === 'bengali' ? bengaliProfile : sampleProfile),
        balance,
        ledger: [{ id: 'welcome', amount: balance, type: 'bonus', description: 'Welcome credits', created_at: '2026-12-01T09:00:00+00:00' }],
        sessions: [],
        claimed: false,
        account: newAccount(scenario),
      };
      users.set(email, user);
      if (scenario === 'past') user.sessions.push(...pastRuns());
      if (scenario === 'waiting') user.sessions.push(waitingRun());
    }
    return user;
  }

  function authSession(email: string, lifeSeconds = 3600) {
    const user = userFor(email);
    const exp = Math.floor(Date.now() / 1000) + lifeSeconds;
    const access = `${b64({ alg: 'ES256', typ: 'JWT' })}.${b64({ sub: user.id, email, exp, role: 'authenticated' })}.sig`;
    return {
      access_token: access, token_type: 'bearer', expires_in: lifeSeconds, expires_at: exp,
      refresh_token: `refresh.${b64(email)}`,
      user: { id: user.id, email, aud: 'authenticated', role: 'authenticated', email_confirmed_at: '2026-12-01T00:00:00Z', app_metadata: {}, user_metadata: {}, identities: [{ id: user.id }], created_at: '2026-12-01T00:00:00Z' },
    };
  }

  const json = (status: number, body: unknown, headers: Record<string, string> = {}) =>
    new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json', ...headers } });
  const problem = (status: number, code: string, extras: Record<string, unknown> = {}) =>
    json(status, { type: 'about:blank', title: code, status, code, request_id: 'mock-request', ...extras });
  // Every success goes through its contract first, so the mock cannot drift from the client.
  const reply = (schema: { parse: (v: unknown) => unknown }, body: unknown, status = 200) => {
    schema.parse(body);
    return json(status, body);
  };

  async function auth(path: string, request: Request, url: URL): Promise<Response> {
    const body = request.method === 'GET' || path === '/logout' ? {} : await request.json().catch(() => ({}));
    const bad = (code: string, msg: string, status = 400) => json(status, { code: status, error_code: code, msg });
    if (path === '/token' && url.searchParams.get('grant_type') === 'password') {
      if (body.password === 'wrong-password') return bad('invalid_credentials', 'Invalid login credentials');
      // "expired" users sign in, then every API call answers 401.
      return json(200, authSession(body.email));
    }
    if (path === '/token') {
      const email: string = unb64(String(body.refresh_token).split('.')[1] ?? '');
      return json(200, authSession(email));
    }
    if (path === '/signup') return json(200, { ...authSession(body.email).user, email_confirmed_at: null });
    if (path === '/resend' || path === '/recover' || path === '/logout') return json(200, {});
    if (path === '/user') {
      const email = emailFrom(request);
      return email ? json(200, authSession(email).user) : bad('bad_jwt', 'invalid token', 401);
    }
    return json(404, {});
  }

  function emailFrom(request: Request): string | null {
    const token = request.headers.get('authorization')?.replace('Bearer ', '') ?? '';
    try {
      const claims = unb64(token.split('.')[1] ?? '');
      return claims.exp * 1000 > Date.now() ? claims.email : null;
    } catch {
      return null;
    }
  }

  const price = (templateId: string | null, coverLetter: boolean, deep = false) => {
    const tier = TIER_PRICE[templates.find((t) => t.id === templateId)?.tier ?? 'standard'] ?? 8;
    const cover = coverLetter ? LETTER_PRICE : 0;
    return { total: tier + cover + (deep ? 3 : 0), tier, cover, deep: deep ? 3 : 0 };
  };

  const charge = (user: User, run: Run, amount: number, description: string) => {
    user.balance -= amount;
    user.ledger.unshift({ id: newId('tx'), amount: -amount, type: 'spend', description, created_at: new Date().toISOString(), session_id: run.id });
  };

  async function handle(request: Request): Promise<Response> {
    const url = new URL(request.url);
    const path = url.pathname;
    if (path.startsWith('/auth/v1/')) return auth(path.slice('/auth/v1'.length), request, url);
    if (path === '/templates') return reply(c.templateList, { templates });
    const thumb = /^\/templates\/([^/]+)\/thumbnail\.webp$/.exec(path);
    if (thumb) return thumbnail(thumb[1]!) ?? json(404, { detail: 'Template not found' });

    const email = emailFrom(request);
    if (!email) return json(401, { detail: 'Invalid or expired token' });
    const scenario = scenarioOf(email);
    if (scenario === 'expired') return json(401, { detail: 'Invalid or expired token' });
    const user = userFor(email);
    const method = request.method;
    if (path.startsWith('/jd/')) return jdRoute({ problem, reply }, path, request);
    const isUpload = path === '/profile/photo' && method === 'POST';
    const body = method === 'POST' && !isUpload ? await request.json().catch(() => ({})) : {};
    const parts = path.split('/').filter(Boolean);
    const owned = (id: string) => user.sessions.find((s) => s.id === id);
    const byJob = (id: string) => user.sessions.find((s) => s.jobId === id || s.letterJob?.id === id);

    if (path === '/profile' && method === 'GET') {
      if (scenario === 'broken') return problem(503, 'DB_UNAVAILABLE');
      return reply(c.profileResponse, { profile: user.profile });
    }
    if (path === '/profile') {
      user.profile = { ...user.profile, ...body };
      return reply(c.message, { message: 'Profile saved successfully' });
    }
    if (path === '/profile/photo') return photoRoute({ json, problem, reply }, user, method, request);
    if (path === '/profile/import-cv') {
      const jobId = newId('import');
      imports.set(jobId, { read: false, userId: user.id, readyAt: Date.now() + stepMs });
      runs.addImport(jobId);
      return reply(c.jobStarted, { job_id: jobId }, 202);
    }
    if (parts[0] === 'profile' && parts[1] === 'import') {
      const job = imports.get(parts[2]!);
      if (!job || job.userId !== user.id) return problem(404, 'JOB_NOT_FOUND');
      if (Date.now() < job.readyAt) return reply(c.importResult, { status: 'running' }, 202);
      if (job.read) return problem(410, 'IMPORT_RESULT_GONE');
      job.read = true;
      return reply(c.importResult, { profile: importedCv });
    }

    const accountReply = accountRoute(path, request.method, user.account, scenarioOf(user.email), user.email, reply, problem);
    if (accountReply) return accountReply;
    const adminReply = scenarioOf(user.email) === 'owner' ? adminRoute(path.split('?')[0]!, request.method, body ?? {}, admin, reply) : null;
    if (adminReply) return adminReply;

    if (path === '/billing/balance') {
      return reply(c.balance, { balance: user.balance, held: 0, total: user.balance, cost_per_cv: 8, buy_credits_live: false });
    }
    if (path === '/billing/ledger') {
      const from = Number(url.searchParams.get('cursor') ?? 0);
      const page = user.ledger.slice(from, from + 10);
      return reply(c.ledger, { items: page, next_cursor: from + 10 < user.ledger.length ? String(from + 10) : null });
    }
    if (path === '/billing/price-quote') {
      const p = price(url.searchParams.get('template_id'), url.searchParams.get('cover_letter') === 'true', url.searchParams.get('deep_tailoring') === 'true');
      return reply(c.quote, { price: p.total, breakdown: { tier: p.tier, cover_letter: p.cover, deep_tailoring: p.deep }, tier: p.tier > 10 ? 'premium' : p.tier > 8 ? 'designed' : 'standard', available: user.balance, sufficient: user.balance >= p.total, daily_remaining: 5 });
    }
    if (path === '/billing/claim-signup-bonus') {
      const status = user.claimed ? 'already_granted' : 'granted';
      user.claimed = true;
      return reply(c.bonus, { status, balance: user.balance });
    }

    if (path === '/sessions') {
      return reply(c.sessionList, historyPage(user.sessions.map((s) => runs.view(s)).reverse(), url));
    }
    if (path === '/sessions/start') {
      if (!user.profile) return problem(422, 'PROFILE_INCOMPLETE', { missing: ['experience'] });
      const p = price(body.template_id ?? null, !!body.cover_letter, !!body.deep_tailoring);
      if (user.balance < p.total) return problem(402, 'INSUFFICIENT_CREDITS', { credits_required: p.total, credits_available: user.balance });
      if (body.quoted_price != null && body.quoted_price !== p.total) return problem(409, 'PRICE_CHANGED', { price: p.total });
      const run = runs.start({
        id: newId('session'), jobId: newId('job'), jd: body.job_description || sampleJd, price: p.total,
        templateId: body.template_id ?? 'classic', coverLetter: !!body.cover_letter,
        paidTier: templates.find((t) => t.id === body.template_id)?.tier ?? 'standard',
        asks: ['questions', 'stop', 'late', 'lapses'].includes(scenario), hold: ['stop', 'late'].includes(scenario),
        fails: scenario === 'fails', slow: scenario === 'slow' ? 8 : 1,
      });
      user.sessions.push(run);
      charge(user, run, p.total, 'CV generation');
      return reply(c.sessionStarted, { thread_id: run.id, job_id: run.jobId, status: 'running', price: p.total, balance: user.balance }, 202);
    }
    if (parts[0] === 'sessions') {
      const run = owned(parts[1]!);
      if (!run) return json(404, { detail: 'Session not found' });
      const action = parts[2];
      if (action === 'status') return reply(c.sessionState, runs.state(run));
      if (action === 'preview' && method === 'POST') return previewRoute({ json, problem, reply }, run, body, scenario === 'long' ? 4 : 2);
      if (action === 'result' || action === 'review' || action === 'download') return resultRoute({ problem, reply }, run, action, scenario, request);
      if (action === 'cover-letter' && parts[3] === 'generate') {
        const jobId = newId('letter');
        return orderLetter({ problem, reply }, user, run, jobId, () => runs.writeLetter(run, jobId, scenario === 'quiet'));
      }
      if (action === 'template' && method === 'POST') return switchRoute({ json, problem, reply }, user, run, body, newId);
      if (action === 'reply' || action === 'cover-letter-options') {
        if (run.status !== 'awaiting_hitl' && run.status !== 'awaiting_cover_letter_options') return problem(409, 'SESSION_NOT_AWAITING_INPUT');
        run.reply = body;
        if (scenario === 'lapses') {
          stop(user, run, false, 'expired');
          return problem(409, 'SESSION_NOT_AWAITING_INPUT');
        }
        runs.resume(run);
        return reply(c.resumed, { status: 'resumed', job_id: run.jobId });
      }
      if (action === 'cancel') {
        const released = stop(user, run);
        return released == null ? problem(409, 'JOB_NOT_CANCELLABLE') : reply(c.sessionCancel, { status: 'cancelled', credits_returned: released });
      }
      if (action === 'cover-letter' && parts[3] === 'check') {
        return reply(r.letterCheck, { claims: flaggedClaims(scenario, run.id) });
      }
      if (action === 'cover-letter' && parts[3] === 'confirm') {
        confirmedLetters.add(run.id);
        return reply(r.letterCheck, { claims: [] });
      }
      if (action === 'cover-letter') {
        run.letter = body.text;
        return json(200, { message: 'Cover letter saved', has_pdf: true, page_count: 1 });
      }
    }
    if (parts[0] === 'jobs') {
      const jobId = parts[1]!;
      const run = byJob(jobId);
      if (!run && !imports.has(jobId)) return problem(404, 'JOB_NOT_FOUND');
      if (parts[2] === 'events') return runs.stream(jobId, Number(request.headers.get('last-event-id') ?? 0), request.signal);
      if (run && jobId === run.letterJob?.id) {
        const running = run.letterJob.status === 'running';
        if (parts[2] === 'cancel') {
          if (!running) return problem(409, 'JOB_NOT_CANCELLABLE');
          runs.cancelLetter(run, LETTER_PRICE);
          user.balance += LETTER_PRICE;
          return reply(c.jobCancel, { job_id: jobId, status: 'cancelled', refund: { captured: 0, released: LETTER_PRICE } });
        }
        return reply(c.jobState, { ...runs.job(jobId, Number(url.searchParams.get('after_seq') ?? 0)), refund_now: running ? { captured: 0, released: LETTER_PRICE } : null });
      }
      if (parts[2] === 'cancel' && run) {
        const running = run.status === 'running';
        // "late" users lose the race: the CV is done before the stop arrives.
        if (scenario === 'late') runs.complete(run);
        const released = stop(user, run, running);
        if (released == null) return problem(409, 'JOB_NOT_CANCELLABLE');
        if (running) return reply(c.jobCancel, { job_id: jobId, status: 'cancelling', refund: null }, 202);
        return reply(c.jobCancel, { job_id: jobId, status: 'cancelled', refund: { captured: run.price - released, released } });
      }
      const view = runs.job(jobId, Number(url.searchParams.get('after_seq') ?? 0));
      const live = run && view.status === 'running';
      return reply(c.jobState, { ...view, refund_now: live ? { captured: 2, released: run.price - 2 } : null });
    }
    return json(404, { detail: 'Not found' });
  }

  function stop(user: User, run: Run, later = false, as: Run['status'] = 'cancelled'): number | null {
    if (['complete', 'error', 'cancelled'].includes(run.status)) return null;
    const released = Math.max(0, run.price - 2);
    runs.cancel(run, { captured: run.price - released, released }, later ? stepMs * 3 : 0, as);
    user.balance += released;
    user.ledger.unshift({ id: newId('tx'), amount: released, type: 'refund', description: 'Refund for a stopped CV', created_at: new Date().toISOString() });
    return released;
  }

  return { handle, userFor, close: () => runs.close() };
}
