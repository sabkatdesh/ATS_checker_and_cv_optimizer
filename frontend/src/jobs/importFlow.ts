// Follows a CV-import job to its end. The profile is only returned, never applied.
import i18n from '../i18n/index.ts';
import { errorMessage, type ApiResult } from '../api/errors.ts';
import type { GetToken } from '../api/client.ts';
import { openJobStream, type JobStreamOptions } from './jobStream.ts';

const RESULT_POLL_MS = 4000;
const MAX_RESULT_POLLS = 60;
const DEADLINE_MS = 10 * 60 * 1000;

export type ImportOutcome = { profile: Record<string, unknown>; error?: undefined } | { error: string; profile?: undefined };
export type Tracked = Promise<ImportOutcome> & { cancel(): void };

export interface TrackOptions {
  jobId: string;
  getToken: GetToken;
  getResult: (jobId: string) => Promise<ApiResult>;
  open?: (options: JobStreamOptions) => { close(): void };
  sleep?: (ms: number) => Promise<unknown>;
  deadlineMs?: number;
  after?: (fn: () => void, ms: number) => () => void;
}

/** null once the caller has gone, so a closed tab leaves no stream running. */
export async function runImport({
  start,
  isMounted,
  onTracking,
  track = trackImport,
  ...tracking
}: Omit<TrackOptions, 'jobId'> & {
  start: () => Promise<ApiResult>;
  isMounted: () => boolean;
  onTracking: (tracked: Tracked) => void;
  track?: (options: TrackOptions) => Tracked;
}): Promise<ImportOutcome | null> {
  const started = await start();
  if (!isMounted()) return null;
  if (!started.ok || !started.data.job_id) {
    return { error: errorMessage(started, i18n.t('jobs:import.startFailed')) };
  }
  const tracked = track({ ...tracking, jobId: String(started.data.job_id) });
  onTracking(tracked);
  const outcome = await tracked;
  return isMounted() ? outcome : null;
}

export function trackImport({
  jobId,
  getToken,
  getResult,
  open = openJobStream,
  sleep = (ms) => new Promise((r) => setTimeout(r, ms)),
  deadlineMs = DEADLINE_MS,
  after = (fn, ms) => {
    const t = setTimeout(fn, ms);
    return () => clearTimeout(t);
  },
}: TrackOptions): Tracked {
  const failed = () => ({ error: i18n.t('jobs:import.failed') });
  let cancel = () => {};
  const promise = new Promise<ImportOutcome>((resolve) => {
    let settled = false;
    let reading = false;
    let stream: { close(): void } | null = null;
    const isSettled = () => settled;

    const finish = (out: ImportOutcome) => {
      if (settled) return;
      settled = true;
      stopTimer();
      stream?.close();
      resolve(out);
    };
    const stopTimer = after(() => finish({ error: i18n.t('jobs:import.timedOut') }), deadlineMs);
    cancel = () => finish(failed());

    // 200 profile | 202 still running | 410 gone | 404 not ours | problem body on failure.
    async function readResult(isFailure: boolean) {
      if (reading) return;
      reading = true;
      for (let i = 0; i < MAX_RESULT_POLLS && !isSettled(); i++) {
        const res = await getResult(jobId).catch(() => ({ ok: false, status: 0, data: {} }) as ApiResult);
        if (res.ok && res.status === 200 && res.data?.profile) {
          return finish({ profile: res.data.profile as Record<string, unknown> });
        }
        if (res.status === 410) return finish({ error: i18n.t('jobs:import.gone') });
        if (res.status === 404) return finish(failed());
        const pending = res.ok && res.status === 202;
        if (!pending && !(res.status === 0 && !isFailure)) {
          return finish({ error: errorMessage(res, i18n.t('jobs:import.failed')) });
        }
        await sleep(RESULT_POLL_MS);
      }
      finish(failed());
    }

    stream = open({
      jobId,
      getToken,
      onEvent: (event) => {
        if (event.type === 'done') void readResult(false);
        else if (event.type === 'error' || event.type === 'cancelled') void readResult(true);
      },
      onState: (s) => {
        if (s === 'auth' || s === 'notfound') void readResult(false);
        else if (s === 'closed') void readResult(true);
      },
    });
    if (isSettled()) stream?.close();
  }) as Tracked;
  promise.cancel = () => cancel();
  return promise;
}
