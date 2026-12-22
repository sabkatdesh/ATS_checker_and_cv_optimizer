import { test } from 'vitest'
import assert from 'node:assert/strict'
import { runImport, trackImport } from '../src/jobs/importFlow.ts'

const PROFILE = { full_name: 'A', skills: { hard_skills: ['x'] } }

// A stream stand-in the test drives by hand.
function fakeOpen() {
  const h = { closed: false }
  h.open = (opts) => { h.opts = opts; return { close: () => { h.closed = true } } }
  return h
}

const run = (h, results, extra = {}) => {
  const calls = []
  const p = trackImport({
    jobId: 'j1',
    open: h.open,
    getToken: async () => 't',
    getResult: async (id) => { calls.push(id); return results.shift() ?? { ok: false, status: 500, data: {} } },
    sleep: async () => {},
    ...extra,
  })
  return { p, calls }
}

const settle = () => new Promise((r) => setImmediate(r))

test('import: done event fetches the result and returns the profile', async () => {
  const h = fakeOpen()
  const { p, calls } = run(h, [{ ok: true, status: 200, data: { profile: PROFILE } }])
  await settle()
  h.opts.onEvent({ seq: 1, type: 'done', data: { job_id: 'j1' } })
  assert.deepEqual(await p, { profile: PROFILE })
  assert.equal(calls.length, 1, 'the result is read once')
  assert.ok(h.closed)
})

test('import: an error event gives an error and no profile', async () => {
  const h = fakeOpen()
  const { p } = run(h, [{ ok: false, status: 422, data: { detail: 'We could not read this CV.' } }])
  await settle()
  h.opts.onEvent({ seq: 1, type: 'error', data: { code: 'IMPORT_FAILED', message_key: 'k' } })
  const out = await p
  assert.equal(out.profile, undefined)
  assert.equal(out.error, 'We could not read this CV.')
})

test('import: 410 on the result is an error, never a profile', async () => {
  const h = fakeOpen()
  const { p } = run(h, [{ ok: false, status: 410, data: { code: 'IMPORT_RESULT_GONE', detail: 'gone' } }])
  await settle()
  h.opts.onEvent({ seq: 1, type: 'done', data: { job_id: 'j1' } })
  const out = await p
  assert.equal(out.profile, undefined)
  assert.match(out.error, /import/i)
})

test('import: 404 on the result is an error', async () => {
  const h = fakeOpen()
  const { p } = run(h, [{ ok: false, status: 404, data: {} }])
  await settle()
  h.opts.onEvent({ seq: 1, type: 'done', data: { job_id: 'j1' } })
  assert.ok((await p).error)
})

test('import: a result that is still running (202) is polled again', async () => {
  const h = fakeOpen()
  const { p, calls } = run(h, [
    { ok: true, status: 202, data: { status: 'running' } },
    { ok: true, status: 200, data: { profile: PROFILE } },
  ])
  await settle()
  h.opts.onEvent({ seq: 1, type: 'done', data: { job_id: 'j1' } })
  assert.deepEqual(await p, { profile: PROFILE })
  assert.equal(calls.length, 2)
})

test('import: when the stream cannot authenticate it falls back to polling the result', async () => {
  const h = fakeOpen()
  const { p } = run(h, [
    { ok: true, status: 202, data: { status: 'running' } },
    { ok: true, status: 200, data: { profile: PROFILE } },
  ])
  await settle()
  h.opts.onState('auth')
  assert.deepEqual(await p, { profile: PROFILE })
})

test('import: a stream that closes with no terminal event surfaces the result status', async () => {
  const h = fakeOpen()
  const { p } = run(h, [{ ok: false, status: 410, data: {} }])
  await settle()
  h.opts.onState('closed')
  const out = await p
  assert.equal(out.profile, undefined)
  assert.ok(out.error)
})

test('import: an overall deadline resolves with an error', async () => {
  const h = fakeOpen()
  let fire
  const { p } = run(h, [], { after: (fn) => { fire = fn; return () => {} }, deadlineMs: 1 })
  await settle()
  fire()
  const out = await p
  assert.equal(out.profile, undefined)
  assert.match(out.error, /too long/)
  assert.ok(h.closed)
})

test('import: cancel() ends it and closes the stream', async () => {
  const h = fakeOpen()
  const { p } = run(h, [])
  await settle()
  p.cancel()
  assert.ok((await p).error)
  assert.ok(h.closed)
})

// The component's side of an import: `mounted` is its mounted flag.
function component(started) {
  const c = { mounted: true, opened: 0, tracking: null }
  c.stream = fakeOpen()
  c.outcome = runImport({
    start: () => started,
    isMounted: () => c.mounted,
    onTracking: (tracked) => { c.tracking = tracked },
    open: (opts) => { c.opened++; return c.stream.open(opts) },
    getToken: async () => 't',
    getResult: async () => ({ ok: true, status: 200, data: { profile: PROFILE } }),
    sleep: async () => {},
  })
  return c
}
const STARTED = { ok: true, status: 202, data: { job_id: 'j1' } }

test('import: leaving while the start request is out opens no stream', async () => {
  let reply
  const c = component(new Promise((r) => { reply = r }))
  await settle()
  c.mounted = false
  reply(STARTED)
  assert.equal(await c.outcome, null)
  assert.equal(c.opened, 0)
  assert.equal(c.tracking, null)
})

test('import: leaving while it runs closes the stream and returns nothing', async () => {
  const c = component(Promise.resolve(STARTED))
  await settle()
  assert.equal(c.opened, 1)
  c.mounted = false
  c.tracking.cancel()
  assert.equal(await c.outcome, null)
  assert.ok(c.stream.closed)
})

test('import: a start and its result go to a mounted caller', async () => {
  const c = component(Promise.resolve(STARTED))
  await settle()
  c.stream.opts.onEvent({ seq: 1, type: 'done', data: { job_id: 'j1' } })
  assert.deepEqual(await c.outcome, { profile: PROFILE })
})

test('import: a refused start is an error and opens no stream', async () => {
  const c = component(Promise.resolve({ ok: false, status: 503, data: { detail: 'Busy, try again.' } }))
  assert.equal((await c.outcome).error, 'Busy, try again.')
  assert.equal(c.opened, 0)
})
