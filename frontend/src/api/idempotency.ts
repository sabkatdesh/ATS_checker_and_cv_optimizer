import type { ApiResult } from './errors.ts';

// One key belongs to one submission (a path plus its body): a retry reuses it, a changed body
// gets a new one, and a success ends it.

const MAX_ATTEMPTS = 5;

type Send = (path: string, token: string, body: unknown, headers: Record<string, string>) => Promise<ApiResult>;

const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));
const stillRunning = (res: ApiResult) => res.status === 409 && res.data.code === 'IDEMPOTENCY_IN_PROGRESS';

// getRandomValues, unlike randomUUID, also works on plain http.
const randomKey = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join('');

export function createIdempotentPoster({
  send,
  newKey = randomKey,
  sleep = pause,
}: {
  send: Send;
  newKey?: () => string;
  sleep?: (ms: number) => Promise<unknown>;
}) {
  const open = new Map<string, { fingerprint: string; key: string }>();

  return async function post(
    path: string,
    token: string,
    body?: unknown,
    extraHeaders?: Record<string, string>,
  ): Promise<ApiResult> {
    const fingerprint = JSON.stringify(body ?? null);
    let submission = open.get(path);
    if (submission?.fingerprint !== fingerprint) {
      submission = { fingerprint, key: newKey() };
      open.set(path, submission);
    }
    const headers = { ...extraHeaders, 'Idempotency-Key': submission.key };
    try {
      let res = await send(path, token, body, headers);
      for (let attempt = 1; attempt < MAX_ATTEMPTS && stillRunning(res); attempt++) {
        await sleep(Number(res.data.retry_after ?? 1) * 1000);
        res = await send(path, token, body, headers);
      }
      if (res.ok && open.get(path) === submission) open.delete(path);
      return res;
    } catch {
      return { data: {}, status: 0, ok: false };
    }
  };
}
