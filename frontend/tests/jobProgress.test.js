import { test } from 'vitest'
import assert from 'node:assert/strict'
import { initialProgress, reduceProgress, connectionOf } from '../src/jobs/jobProgress.ts'
import { stageLabel, stageStep } from '../src/jobs/runProgress.ts'

const ev = (seq, type, data) => ({ seq, type, data })
const fold = (events) => events.reduce(reduceProgress, initialProgress)

test('tracks stage and pct from events and keeps the highest pct', () => {
  const s = fold([
    ev(1, 'stage', { stage: 'analyse', label_key: 'stage.analyse' }),
    ev(2, 'progress', { stage: 'analyse', pct: 40, message_key: 'm' }),
    ev(3, 'progress', { stage: 'rewrite', pct: 30, message_key: 'm' }),
  ])
  assert.equal(s.status, 'running')
  assert.equal(s.stage, 'rewrite')
  assert.equal(s.pct, 40)
  assert.equal(s.events.length, 3)
})

test('an empty-question event is ignored for the form', () => {
  const s = fold([
    ev(1, 'stage', { stage: 'rewrite', label_key: 'k' }),
    ev(2, 'question', { questions: [], expires_at: '2027-01-01T00:00:00Z' }),
  ])
  assert.equal(s.questions, null)
  assert.equal(s.status, 'running')
  const asked = fold([
    ev(1, 'question', { questions: [{ id: 'q1', text: 'Why?' }], expires_at: 'x' }),
  ])
  assert.equal(asked.questions.length, 1)
  assert.equal(asked.status, 'awaiting_input')
})

test('terminal events set status, refund and error code', () => {
  const cancelled = fold([ev(1, 'cancelling', { refund: null }),
    ev(2, 'cancelled', { refund: { captured: 2, released: 8 } })])
  assert.equal(cancelled.status, 'cancelled')
  assert.deepEqual(cancelled.refund, { captured: 2, released: 8 })
  const done = fold([ev(1, 'done', { job_id: 'j' })])
  assert.equal(done.status, 'succeeded')
  assert.equal(done.pct, 100)
  const failed = fold([ev(1, 'error', { code: 'LLM_FAILED', message_key: 'k', refund: null })])
  assert.equal(failed.status, 'failed')
  assert.equal(failed.errorCode, 'LLM_FAILED')
})

test('connection maps stream states', () => {
  assert.equal(connectionOf('live'), 'live')
  assert.equal(connectionOf('reconnecting'), 'reconnecting')
  assert.equal(connectionOf('polling'), 'polling')
  assert.equal(connectionOf('auth'), 'offline')
  assert.equal(connectionOf('notfound'), 'offline')
  assert.equal(connectionOf('closed'), 'live')
})

test('the live stage and the refund come from the events', () => {
  const s = fold([
    ev(1, 'stage', { stage: 'rewrite', label_key: 'k' }),
    ev(2, 'progress', { stage: 'rewrite', pct: 55, message_key: 'm' }),
  ])
  assert.equal(stageLabel(s.stage), 'Rewriting and optimizing')
  assert.equal(stageStep(s.stage), 3)
  assert.equal(stageLabel('something_new'), 'Something new')
  assert.equal(stageLabel(null), 'Starting')

  const after = fold([ev(3, 'cancelled', { refund: { captured: 2, released: 8 } })])
  assert.deepEqual(after.refund, { captured: 2, released: 8 })
})
