// Idempotency-Key lifecycle for mutating calls. One key belongs to one submission (a path
// plus its body): a retry of that submission reuses it, a changed body gets a new one, and
// a success ends it, so sending the same body again later is a new submission.

const MAX_ATTEMPTS = 5

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

const stillRunning = (res) =>
  res.status === 409 && res.data.code === 'IDEMPOTENCY_IN_PROGRESS'

// 32 hex characters. Unlike randomUUID, getRandomValues also works on plain http.
const randomKey = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0'))
    .join('')

// send(path, token, body, headers) resolves to { data, status, ok } and throws on a
// network failure, which is reported here as status 0.
export function createIdempotentPoster({ send, newKey = randomKey, sleep = pause }) {
  const open = new Map() // path -> { fingerprint, key }

  return async function post(path, token, body, extraHeaders) {
    const fingerprint = JSON.stringify(body ?? null)
    let submission = open.get(path)
    if (submission?.fingerprint !== fingerprint) {
      submission = { fingerprint, key: newKey() }
      open.set(path, submission)
    }
    const headers = { ...extraHeaders, 'Idempotency-Key': submission.key }

    try {
      let res = await send(path, token, body, headers)
      // The first attempt is still running: wait, then ask for its stored answer.
      for (let attempt = 1; attempt < MAX_ATTEMPTS && stillRunning(res); attempt++) {
        await sleep((res.data.retry_after ?? 1) * 1000)
        res = await send(path, token, body, headers)
      }
      if (res.ok && open.get(path) === submission) open.delete(path)
      return res
    } catch {
      return { data: {}, status: 0, ok: false }
    }
  }
}
