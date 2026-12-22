// The generation in progress, so a paused run can still be answered or cancelled after a
// tab switch or a reload. Only the thread id is stored, per user.

const storageKey = (userId) => `cvo.active_run.${userId}`

export function createActiveRunStore(storage = () => window.localStorage) {
  const attempt = (use) => {
    try { return use(storage()) } catch { return null } // storage unavailable
  }
  const load = (userId) => attempt((s) => s.getItem(storageKey(userId)))

  return {
    load,
    save: (userId, threadId) => { attempt((s) => s.setItem(storageKey(userId), threadId)) },
    // Only that run: a newer one may have been stored meanwhile.
    clear: (userId, threadId) => {
      if (load(userId) === threadId) attempt((s) => s.removeItem(storageKey(userId)))
    },
  }
}

const FINISHED = ['complete', 'ineligible', 'error'] // each has its own result screen
const STOPPED = ['cancelled', 'expired'] // nothing to show but why

// What a status poll's answer means: 'active', 'finished', 'stopped', 'gone' or 'retry'.
export function pollOutcome({ ok, status, data }) {
  if (!ok) return status === 404 ? 'gone' : 'retry'
  if (STOPPED.includes(data.status)) return 'stopped'
  return FINISHED.includes(data.status) ? 'finished' : 'active'
}

// The run's job id, for live progress and Stop: the one a start or reply gave, else the poll's
// (a reloaded page has only the thread id).
export const jobIdFrom = (known, data) => known ?? data?.job_id ?? null

// An action on a run that no longer exists, or has already ended.
export const isRunGone = ({ status, data }) =>
  status === 404 || data.code === 'JOB_NOT_CANCELLABLE'

export const stoppedNotice = (status) =>
  status === 'expired'
    ? 'That generation expired before it finished. You can start a new one.'
    : 'That generation was cancelled. You can start a new one.'
