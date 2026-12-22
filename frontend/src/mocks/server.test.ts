import { createApiClient } from '../api/client';
import { createApi, asResult } from '../api/endpoints';
import { openJobStream } from '../jobs/jobStream';
import { runImport } from '../jobs/importFlow';
import { sampleJd } from './fixtures';
import { createMockServer } from './server';

const server = createMockServer({ stepMs: 2 });
afterAll(() => server.close());
const fetchImpl = ((url: string, init?: RequestInit) => server.handle(new Request(url, init))) as typeof fetch;

async function signIn(name: string) {
  const res = await fetchImpl('http://api.test/auth/v1/token?grant_type=password', {
    method: 'POST',
    body: JSON.stringify({ email: `${name}@example.test`, password: 'test-password' }),
  });
  const token = ((await res.json()) as { access_token: string }).access_token;
  const onAuthLost = vi.fn();
  const getToken = async () => token;
  const api = createApi(createApiClient({ baseUrl: 'http://api.test', getToken, onAuthLost, fetchImpl }));
  return { api, getToken, onAuthLost };
}

const follow = (jobId: string, getToken: () => Promise<string>, until: string) =>
  new Promise<string[]>((resolve) => {
    const seen: string[] = [];
    const stream = openJobStream({
      jobId, getToken, fetchImpl, baseUrl: 'http://api.test',
      onEvent: (e) => {
        seen.push(e.type);
        if (e.type === until) {
          stream.close();
          resolve(seen);
        }
      },
    });
  });

it('runs a generation to the end and charges it', async () => {
  const t = await signIn('happy');
  const started = await t.api.startSession({ job_description: sampleJd, cover_letter: false });
  const events = await follow(started.job_id, t.getToken, 'done');
  expect(events).toContain('progress');
  expect(await t.api.getStatus(started.thread_id)).toMatchObject({ status: 'complete', ats_score: 81 });
  expect((await t.api.getBalance()).balance).toBe(56);
  expect((await t.api.getSessions()).map((s) => s.thread_id)).toEqual([started.thread_id]);
});

it('pauses for a question, resumes, and can be stopped with a refund', async () => {
  const t = await signIn('stop');
  const started = await t.api.startSession({ job_description: sampleJd, cover_letter: false });
  await follow(started.job_id, t.getToken, 'question');
  await t.api.reply(started.thread_id, { skipped: true });
  const stopped = await t.api.cancelJob(started.job_id);
  // A running job stops later; the refund arrives with the last event.
  expect(stopped.status).toBe(202);
  expect(await follow(started.job_id, t.getToken, 'cancelled')).toContain('cancelled');
});

it('refuses a run without enough credits', async () => {
  const t = await signIn('insufficient');
  await expect(t.api.startSession({ job_description: sampleJd })).rejects.toMatchObject({ code: 'INSUFFICIENT_CREDITS' });
});

it('imports a CV through the job flow', async () => {
  const t = await signIn('importer');
  const outcome = await runImport({
    start: () => asResult(t.api.importCv('x'.repeat(120))),
    getResult: (id) => asResult(t.api.getImportResult(id)),
    getToken: t.getToken,
    isMounted: () => true,
    onTracking: () => {},
    sleep: () => new Promise((r) => setTimeout(r, 2)),
    open: (options) => openJobStream({ ...options, fetchImpl, baseUrl: 'http://api.test' }),
  });
  expect(outcome?.profile).toMatchObject({ meta: { full_name: 'Imported Person' } });
});

it('signs out a user whose session the API rejects', async () => {
  const t = await signIn('expired');
  await expect(t.api.getBalance()).rejects.toMatchObject({ kind: 'auth' });
  expect(t.onAuthLost).toHaveBeenCalled();
});

it('keeps the same person after a token refresh', async () => {
  const server = createMockServer({ stepMs: 1 });
  const token = async (grant: string, body: unknown) =>
    (await server.handle(new Request(`http://supabase.test/auth/v1/token?grant_type=${grant}`, { method: 'POST', body: JSON.stringify(body) }))).json();
  const first = await token('password', { email: 'happy@example.test', password: 'x' });
  const next = await token('refresh_token', { refresh_token: first.refresh_token });
  expect(next.user.id).toBe(first.user.id);
  server.close();
});
