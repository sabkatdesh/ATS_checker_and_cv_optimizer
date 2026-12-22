// The generation in progress, so a paused run can still be answered or stopped after a reload.
// Only the thread id is stored, per user.
import i18n from '../i18n/index.ts';
import type { ApiResult } from '../api/errors.ts';

const storageKey = (userId: string) => `cvo.active_run.${userId}`;

export function createActiveRunStore(storage: () => Storage = () => window.localStorage) {
  const attempt = <T>(run: (s: Storage) => T): T | null => {
    try {
      return run(storage());
    } catch {
      return null;
    }
  };
  const load = (userId: string) => attempt((s) => s.getItem(storageKey(userId)));
  return {
    load,
    save: (userId: string, threadId: string) => {
      attempt((s) => s.setItem(storageKey(userId), threadId));
    },
    // Only that run: a newer one may have been stored meanwhile.
    clear: (userId: string, threadId: string) => {
      if (load(userId) === threadId) attempt((s) => s.removeItem(storageKey(userId)));
    },
  };
}

const FINISHED = ['complete', 'ineligible', 'error'];
const STOPPED = ['cancelled', 'expired'];

export function pollOutcome({ ok, status, data }: ApiResult) {
  if (!ok) return status === 404 ? 'gone' : 'retry';
  const state = String(data.status);
  if (STOPPED.includes(state)) return 'stopped';
  return FINISHED.includes(state) ? 'finished' : 'active';
}

export const jobIdFrom = (known: string | null | undefined, data?: { job_id?: string | null } | null) =>
  known ?? data?.job_id ?? null;

export const isRunGone = ({ status, data }: Pick<ApiResult, 'status' | 'data'>) =>
  status === 404 || data.code === 'JOB_NOT_CANCELLABLE';

export const stoppedNotice = (status: string) =>
  i18n.t(status === 'expired' ? 'jobs:stopped.expired' : 'jobs:stopped.cancelled');
