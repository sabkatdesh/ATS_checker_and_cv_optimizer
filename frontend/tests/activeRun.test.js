import { test } from 'vitest'
import assert from 'node:assert/strict'
import { createActiveRunStore, isRunGone, jobIdFrom, pollOutcome, stoppedNotice } from '../src/jobs/activeRun.ts'

function memoryStorage() {
  const items = new Map()
  return {
    items,
    getItem: (k) => items.get(k) ?? null,
    setItem: (k, v) => items.set(k, String(v)),
    removeItem: (k) => items.delete(k),
  }
}

test('only the thread id is kept, per user', () => {
  const storage = memoryStorage()
  const runs = createActiveRunStore(() => storage)
  runs.save('user-a', 'thread-1')
  assert.equal(runs.load('user-a'), 'thread-1')
  assert.equal(runs.load('user-b'), null)
  assert.deepEqual([...storage.items.values()], ['thread-1'])
})

test('clearing an old run leaves a newer one', () => {
  const storage = memoryStorage()
  const runs = createActiveRunStore(() => storage)
  runs.save('user-a', 'thread-2')
  runs.clear('user-a', 'thread-1')
  assert.equal(runs.load('user-a'), 'thread-2')
  runs.clear('user-a', 'thread-2')
  assert.equal(runs.load('user-a'), null)
})

test('unavailable storage is ignored', () => {
  const runs = createActiveRunStore(() => { throw new Error('SecurityError') })
  assert.equal(runs.load('user-a'), null)
  runs.save('user-a', 'thread-1')
  runs.clear('user-a', 'thread-1')
})

const poll = (status) => pollOutcome({ ok: true, status: 200, data: { status } })

test('every terminal status ends the run', () => {
  for (const status of ['complete', 'ineligible', 'error']) assert.equal(poll(status), 'finished')
  for (const status of ['cancelled', 'expired']) assert.equal(poll(status), 'stopped')
})

test('a paused or running run is still active', () => {
  for (const status of ['running', 'awaiting_hitl', 'awaiting_cover_letter_options']) {
    assert.equal(poll(status), 'active')
  }
})

test('a missing run is gone and other failures are retried', () => {
  assert.equal(pollOutcome({ ok: false, status: 404, data: {} }), 'gone')
  assert.equal(pollOutcome({ ok: false, status: 503, data: {} }), 'retry')
  assert.equal(pollOutcome({ ok: false, status: 0, data: {} }), 'retry')
})

test('a gone answer to an action is recognised', () => {
  assert.equal(isRunGone({ status: 404, data: { detail: 'Session not found' } }), true)
  assert.equal(isRunGone({ status: 409, data: { code: 'JOB_NOT_CANCELLABLE' } }), true)
  assert.equal(isRunGone({ status: 400, data: {} }), false)
  assert.equal(isRunGone({ status: 0, data: {} }), false)
})

test('a reloaded page takes the job id from the status poll', () => {
  assert.equal(jobIdFrom(null, { status: 'running', job_id: 'job-1' }), 'job-1')
  assert.equal(jobIdFrom('job-1', { status: 'running', job_id: 'job-1' }), 'job-1')
  assert.equal(jobIdFrom('job-1', { status: 'running' }), 'job-1') // an answer without one
  assert.equal(jobIdFrom(null, { status: 'running', job_id: null }), null) // a run without a job
  assert.equal(jobIdFrom(null, undefined), null)
})

test('a stopped run says why', () => {
  assert.match(stoppedNotice('cancelled'), /cancelled/)
  assert.match(stoppedNotice('expired'), /expired/)
})
