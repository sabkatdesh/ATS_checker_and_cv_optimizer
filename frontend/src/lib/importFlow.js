// Follows a CV-import job to its end. The result is only ever returned, never applied:
// the caller fills the profile form from `profile`, and leaves every field alone on `error`.
import { openJobStream } from './jobStream.js'
import { errorMessage } from './apiErrors.js'

const RESULT_POLL_MS = 4000
const MAX_RESULT_POLLS = 60
const DEADLINE_MS = 10 * 60 * 1000
const TIMED_OUT = 'The import is taking too long. Please try again.'
const GONE = 'This import was already fetched or has expired. Please import the CV again.'
const FAILED = 'CV parsing failed. Please try again.'

// Start an import and follow it: { profile } | { error }, or null once the caller has gone
// (`isMounted` is false). It is asked again after the start: a tab closed while the request was
// out must not leave a stream running that nobody can cancel.
export async function runImport({ start, isMounted, onTracking, track = trackImport, ...tracking }) {
  const started = await start()
  if (!isMounted()) return null
  if (!started.ok || !started.data.job_id) return { error: errorMessage(started, 'CV parsing failed.') }
  const tracked = track({ ...tracking, jobId: started.data.job_id })
  onTracking(tracked)
  const outcome = await tracked
  return isMounted() ? outcome : null
}

// -> { profile } | { error }
export function trackImport({
  jobId,
  getToken,
  getResult,
  open = openJobStream,
  sleep = (ms) => new Promise((r) => setTimeout(r, ms)),
  deadlineMs = DEADLINE_MS,
  after = (fn, ms) => { const t = setTimeout(fn, ms); return () => clearTimeout(t) },
}) {
  let cancel = () => {}
  const promise = new Promise((resolve) => {
    let settled = false
    let stream = null
    let reading = false

    const stopTimer = after(() => finish({ error: TIMED_OUT }), deadlineMs)
    cancel = () => finish({ error: FAILED })

    const finish = (out) => {
      if (settled) return
      settled = true
      stopTimer()
      stream?.close()
      resolve(out)
    }

    // 200 profile | 202 still running | 410 gone | 404 not ours | problem body on failure.
    async function readResult(isFailure) {
      if (reading) return
      reading = true
      for (let i = 0; i < MAX_RESULT_POLLS && !settled; i++) {
        const res = await getResult(jobId).catch(() => ({ ok: false, status: 0, data: {} }))
        if (res.ok && res.status === 200 && res.data?.profile) return finish({ profile: res.data.profile })
        if (res.status === 410) return finish({ error: GONE })
        if (res.status === 404) return finish({ error: FAILED })
        const pending = res.ok && res.status === 202
        if (!pending && !(res.status === 0 && !isFailure)) {
          return finish({ error: errorMessage(res, FAILED) })
        }
        await sleep(RESULT_POLL_MS)
      }
      finish({ error: FAILED })
    }

    stream = open({
      jobId,
      getToken,
      onEvent: (ev) => {
        if (ev.type === 'done') readResult(false)
        else if (ev.type === 'error' || ev.type === 'cancelled') readResult(true)
      },
      // No stream and no job polling (expired session, unknown job): ask the result route.
      onState: (s) => {
        if (s === 'auth' || s === 'notfound') readResult(false)
        // Ended with no terminal event (a reaped job): the result route says why.
        else if (s === 'closed') readResult(true)
      },
    })
    if (settled) stream?.close()
  })
  promise.cancel = () => cancel()
  return promise
}
