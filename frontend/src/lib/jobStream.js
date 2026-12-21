// Live progress of one job: a fetch-based SSE reader (EventSource cannot send an
// Authorization header) with a reconnecting stream and a polling fallback.

const DEFAULT_BASE = import.meta.env?.VITE_API_URL || 'http://localhost:8000'
const BACKOFF_MS = [1000, 2000, 4000, 8000] // the last step repeats
const POLL_MS = 4000
const POLL_AFTER_FAILURES = 3
export const TERMINAL_EVENTS = ['done', 'cancelled', 'error']
const TERMINAL_STATUSES = ['succeeded', 'failed', 'cancelled', 'expired']

// Incremental SSE frame parser: push() text as it arrives, onFrame gets
// { id, event, data } for each complete frame. Comment lines (": ping") are dropped.
export function createSseParser(onFrame) {
  let pending = ''
  let frame = { id: null, event: null, data: [] }
  let sawCr = false

  function line(text) {
    if (text === '') {
      if (frame.data.length || frame.event) {
        onFrame({ id: frame.id, event: frame.event, data: frame.data.join('\n') })
      }
      frame = { id: null, event: null, data: [] }
      return
    }
    if (text.startsWith(':')) return
    const at = text.indexOf(':')
    const field = at === -1 ? text : text.slice(0, at)
    let value = at === -1 ? '' : text.slice(at + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'id') frame.id = value
    else if (field === 'event') frame.event = value
    else if (field === 'data') frame.data.push(value)
  }

  return {
    push(chunk) {
      pending += chunk
      let start = 0
      for (let i = 0; i < pending.length; i++) {
        const ch = pending[i]
        if (ch === '\n' && sawCr && i === start) { start = i + 1; sawCr = false; continue }
        sawCr = false
        if (ch === '\n' || ch === '\r') {
          line(pending.slice(start, i))
          start = i + 1
          sawCr = ch === '\r'
        }
      }
      pending = pending.slice(start)
    },
  }
}

export function openJobStream({
  jobId,
  getToken,
  onEvent,
  onState,
  fetchImpl = (...a) => fetch(...a),
  sleep = (ms) => new Promise((r) => setTimeout(r, ms)),
  baseUrl = DEFAULT_BASE,
}) {
  let closed = false
  let lastSeq = 0
  let failures = 0
  let live = false
  let refreshed = false
  let polling = false
  let abort = null

  let shown = null
  let received = 0
  const state = (s) => { if (!closed && s !== shown) { shown = s; onState?.(s) } }

  function finish(s = 'closed') {
    if (closed) return
    state(s)
    closed = true
    abort?.abort()
  }

  function emit(ev) {
    if (closed || !Number.isFinite(ev.seq) || ev.seq <= lastSeq) return
    lastSeq = ev.seq
    received += 1
    onEvent(ev)
    if (TERMINAL_EVENTS.includes(ev.type)) finish()
  }

  // A fresh token per connect; after a 401 one forced refresh, then `auth` is final.
  async function authed(path, extra = {}) {
    const send = async (token) => fetchImpl(`${baseUrl}${path}`, {
      ...extra,
      headers: { Authorization: `Bearer ${token}`, ...extra.headers },
    })
    let res = await send(await getToken())
    if (res.status === 401 && !refreshed) {
      refreshed = true
      res = await send(await getToken({ forceRefresh: true }))
    }
    if (res.status === 401) { finish('auth'); return null }
    if (res.ok) refreshed = false
    return res
  }

  function onFrame(f) {
    if (f.event == null) return
    let data
    try { data = JSON.parse(f.data) } catch { return }
    emit({ seq: Number(f.id), type: f.event, data })
  }

  async function connect() {
    abort = new AbortController()
    const headers = { Accept: 'text/event-stream' }
    if (lastSeq > 0) headers['Last-Event-ID'] = String(lastSeq)
    const res = await authed(`/jobs/${jobId}/events`, { headers, signal: abort.signal })
    if (!res) return 'stop'
    if (res.status === 404) { finish('notfound'); return 'stop' }
    if (!res.ok || !res.body) return 'fail'
    live = true
    const before = received
    state('live')
    const parser = createSseParser(onFrame)
    const decoder = new TextDecoder()
    const reader = res.body.getReader()
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      parser.push(decoder.decode(value, { stream: true }))
      if (closed) break
    }
    live = false
    // A healthy stream delivered something new; an empty close counts as a failure.
    if (received > before) { failures = 0; return 'ended' }
    return 'fail'
  }

  async function poll() {
    const res = await authed(`/jobs/${jobId}?after_seq=${lastSeq}`)
    if (!res) return
    if (res.status === 404) { finish('notfound'); return }
    if (!res.ok) return
    const body = await res.json().catch(() => null)
    if (!body) return
    for (const ev of body.events || []) emit(ev)
    if (!closed && TERMINAL_STATUSES.includes(body.status) && !(body.events || []).length) {
      finish()
    }
  }

  async function streamLoop() {
    while (!closed) {
      let outcome = 'fail'
      try { outcome = await connect() } catch { outcome = closed ? 'stop' : 'fail' }
      live = false
      if (closed || outcome === 'stop') return
      // The stream ended without a terminal event: the job may already be over.
      try { await poll() } catch { /* the reconnect below retries */ }
      if (closed) return
      if (outcome === 'ended') { await sleep(BACKOFF_MS[0]); continue }
      failures += 1
      if (failures < POLL_AFTER_FAILURES) state('reconnecting')
      else if (!polling) { polling = true; pollLoop() }
      await sleep(BACKOFF_MS[Math.min(failures - 1, BACKOFF_MS.length - 1)])
    }
  }

  // Runs beside the reconnect loop once the stream has failed repeatedly.
  async function pollLoop() {
    while (!closed) {
      if (!live) {
        state('polling')
        try { await poll() } catch { /* the next round retries */ }
      }
      await sleep(POLL_MS)
    }
  }

  streamLoop()
  return { close: () => finish('closed') }
}
