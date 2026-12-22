import { test } from 'vitest'
import assert from 'node:assert/strict'
import { openJobStream, createSseParser } from '../src/jobs/jobStream.ts'

const enc = new TextEncoder()

function sseResponse(chunks, { status = 200 } = {}) {
  const body = new ReadableStream({
    start(controller) {
      for (const c of chunks) controller.enqueue(enc.encode(c))
      controller.close()
    },
  })
  return new Response(body, { status, headers: { 'Content-Type': 'text/event-stream' } })
}

const frame = (seq, type, data) => `id: ${seq}\nevent: ${type}\ndata: ${JSON.stringify(data)}\n\n`
const jsonResponse = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const stage = (n) => ({ stage: `s${n}`, label_key: `k${n}` })

// Resolves when `done()` is true, polling the microtask queue (no real timers).
async function until(done, limit = 2000) {
  for (let i = 0; i < limit && !done(); i++) await new Promise((r) => setImmediate(r))
  assert.ok(done(), 'condition never became true')
}

function harness(fetchImpl, extra = {}) {
  const events = []
  const states = []
  const sleeps = []
  const tokens = []
  const stream = openJobStream({
    jobId: 'j1',
    getToken: async (opts) => {
      tokens.push(opts?.forceRefresh ? 'refreshed' : 'cached')
      return opts?.forceRefresh ? 'tok-new' : 'tok-old'
    },
    onEvent: (e) => events.push(e),
    onState: (s) => states.push(s),
    fetchImpl,
    sleep: async (ms) => { sleeps.push(ms); await new Promise((r) => setImmediate(r)) },
    ...extra,
  })
  return { stream, events, states, sleeps, tokens }
}

test('parses multi-line frames and comments', () => {
  const out = []
  const parser = createSseParser((f) => out.push(f))
  parser.push(': ping\r\n\r\n')
  parser.push('id: 4\r\nevent: question\r\ndata: {"a":\r\ndata: 1}\r\n\r\n')
  // a frame split across reads, even mid-line
  parser.push('id: 5\nevent: sta')
  parser.push('ge\ndata: {"stage":"x"}\n')
  parser.push('\n')
  assert.deepEqual(out, [
    { id: '4', event: 'question', data: '{"a":\n1}' },
    { id: '5', event: 'stage', data: '{"stage":"x"}' },
  ])
})

test('sends Last-Event-ID on reconnect', async () => {
  const calls = []
  const replies = [
    sseResponse([frame(1, 'stage', stage(1)), frame(2, 'progress', { stage: 's', pct: 10, message_key: 'm' })]),
    sseResponse([frame(3, 'done', { job_id: 'j1' })]),
  ]
  const { events } = harness(async (url, opts) => {
    if (!url.includes('/events')) return jsonResponse({ status: 'running', events: [] })
    calls.push({ url, opts })
    return replies.shift()
  })
  await until(() => events.length === 3)
  assert.equal(calls[0].opts.headers.Authorization, 'Bearer tok-old')
  assert.equal(calls[0].opts.headers['Last-Event-ID'], undefined)
  assert.equal(calls[1].opts.headers['Last-Event-ID'], '2')
  assert.match(calls[0].url, /\/jobs\/j1\/events$/)
})

test('backs off 1,2,4,8 then polls every 4s', async () => {
  const urls = []
  let polls = 0
  const fetchImpl = async (url) => {
    urls.push(url)
    if (url.includes('/events')) throw new TypeError('network down')
    polls += 1
    return jsonResponse({ status: 'running', events: [] })
  }
  const { stream, sleeps, states } = harness(fetchImpl)
  await until(() => polls >= 3 && sleeps.filter((s) => s === 8000).length >= 2)
  stream.close()
  const steps = sleeps.filter((s, i) => s !== sleeps[i - 1]).slice(0, 4)
  assert.deepEqual(steps, [1000, 2000, 4000, 8000])
  assert.ok(sleeps.filter((s) => s === 8000).length >= 2, 'the backoff caps at 8s')
  assert.ok(sleeps.filter((s) => s === 4000).length >= 3, 'poll cadence is 4s')
  assert.ok(urls.some((u) => /\/jobs\/j1\?after_seq=0$/.test(u)))
  assert.ok(states.includes('reconnecting'))
  assert.ok(states.includes('polling'))
})

test('dedupes by seq across stream and poll', async () => {
  let polled = 0
  const fetchImpl = async (url) => {
    if (url.includes('/events')) throw new TypeError('down')
    polled += 1
    return jsonResponse({
      status: 'running',
      events: [
        { seq: 1, type: 'stage', data: stage(1) },
        { seq: 2, type: 'stage', data: stage(2) },
      ],
    })
  }
  const { stream, events } = harness(fetchImpl)
  await until(() => polled >= 3)
  stream.close()
  assert.deepEqual(events.map((e) => e.seq), [1, 2])
})

test('refreshes the token once on 401', async () => {
  const auths = []
  const fetchImpl = async (url, opts) => {
    auths.push(opts.headers.Authorization)
    if (auths.length <= 2) return new Response('', { status: 401 })
    return sseResponse([frame(1, 'done', { job_id: 'j1' })])
  }
  const { events, states, tokens } = harness(fetchImpl)
  await until(() => states.includes('auth'))
  assert.deepEqual(auths, ['Bearer tok-old', 'Bearer tok-new'])
  assert.equal(tokens.filter((t) => t === 'refreshed').length, 1)
  assert.equal(events.length, 0)
  assert.equal(auths.length, 2, 'no third attempt after auth is reported')
})

test('a refreshed token that works resets the single refresh allowance', async () => {
  const auths = []
  const replies = [
    new Response('', { status: 401 }),
    sseResponse([frame(1, 'stage', stage(1))]),
    new Response('', { status: 401 }),
    sseResponse([frame(2, 'done', { job_id: 'j1' })]),
  ]
  const { events, states } = harness(async (url, opts) => {
    if (!url.includes('/events')) return jsonResponse({ status: 'running', events: [] })
    auths.push(opts.headers.Authorization)
    return replies.shift()
  })
  await until(() => events.length === 2)
  assert.ok(!states.includes('auth'))
})

test('stops on done', async () => {
  let calls = 0
  const { events, states } = harness(async () => {
    calls += 1
    return sseResponse([
      frame(1, 'stage', stage(1)),
      frame(2, 'done', { job_id: 'j1' }),
      frame(3, 'stage', stage(3)),
    ])
  })
  await until(() => states.includes('closed'))
  await new Promise((r) => setImmediate(r))
  assert.deepEqual(events.map((e) => e.type), ['stage', 'done'])
  assert.equal(calls, 1)
})

test('close() stops reconnecting', async () => {
  let calls = 0
  const { stream, sleeps } = harness(async () => { calls += 1; throw new TypeError('down') })
  await until(() => calls >= 2)
  stream.close()
  const seen = { calls, sleeps: sleeps.length }
  for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r))
  assert.equal(calls, seen.calls)
  assert.ok(sleeps.length <= seen.sleeps + 1)
})

test('an empty clean close backs off and starts polling instead of looping hot', async () => {
  let polls = 0
  const fetchImpl = async (url) => {
    if (url.includes('/events')) return sseResponse([': ping\n\n'])
    polls += 1
    return jsonResponse({ status: 'running', events: [] })
  }
  const { stream, sleeps, states } = harness(fetchImpl)
  await until(() => sleeps.includes(8000))
  stream.close()
  const steps = sleeps.filter((s, i) => s !== sleeps[i - 1]).slice(0, 4)
  assert.deepEqual(steps, [1000, 2000, 4000, 8000])
  assert.ok(states.includes('polling'))
  assert.ok(polls >= 1)
})

test('a terminal job with no stored terminal event stops after one poll', async () => {
  let events = 0
  const fetchImpl = async (url) => {
    if (url.includes('/events')) { events += 1; return sseResponse([]) }
    return jsonResponse({ status: 'cancelled', events: [] })
  }
  const { states } = harness(fetchImpl)
  await until(() => states.includes('closed'))
  assert.equal(events, 1)
})

test('a multibyte character split across reads is decoded whole', async () => {
  const bytes = enc.encode(frame(1, 'stage', { stage: 'é€', label_key: 'k' }) + frame(2, 'done', { job_id: 'j1' }))
  const cut = bytes.indexOf(0xc3) + 1 // inside the two-byte "é"
  const body = new ReadableStream({
    start(c) { c.enqueue(bytes.slice(0, cut)); c.enqueue(bytes.slice(cut)); c.close() },
  })
  const { events } = harness(async () => new Response(body, { status: 200 }))
  await until(() => events.length === 2)
  assert.equal(events[0].data.stage, 'é€')
})
