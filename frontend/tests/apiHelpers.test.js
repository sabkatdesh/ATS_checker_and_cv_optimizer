import { test } from 'vitest'
import assert from 'node:assert/strict'
import { createIdempotentPoster } from '../src/api/idempotency.ts'
import { errorMessage } from '../src/api/errors.ts'
import { cancelNotice, cancelWarning } from '../src/jobs/cancelText.ts'

const OK = { ok: true, status: 202, data: {} }
const IN_PROGRESS = {
  ok: false,
  status: 409,
  data: { code: 'IDEMPOTENCY_IN_PROGRESS', retry_after: 1 },
}

// A poster whose transport answers from `replies` (an Error is thrown) and records the keys.
function poster(replies) {
  const keys = []
  let n = 0
  const post = createIdempotentPoster({
    send: async (path, token, body, headers) => {
      keys.push(headers['Idempotency-Key'])
      const next = replies.shift() ?? OK
      if (next instanceof Error) throw next
      return next
    },
    newKey: () => `key-${++n}`,
    sleep: async () => {},
  })
  return { post, keys }
}

test('a retry after a network error reuses the key', async () => {
  const { post, keys } = poster([new TypeError('offline')])
  const failed = await post('/sessions/start', 't', { a: 1 })
  assert.deepEqual(failed, { data: {}, status: 0, ok: false })
  await post('/sessions/start', 't', { a: 1 })
  assert.deepEqual(keys, ['key-1', 'key-1'])
})

test('a changed body gets a new key', async () => {
  const { post, keys } = poster([new TypeError('offline')])
  await post('/sessions/start', 't', { quoted_price: 8 })
  await post('/sessions/start', 't', { quoted_price: 13 })
  assert.deepEqual(keys, ['key-1', 'key-2'])
})

test('after a success the same body is a new submission', async () => {
  const { post, keys } = poster([])
  await post('/sessions/start', 't', { a: 1 })
  await post('/sessions/start', 't', { a: 1 })
  assert.deepEqual(keys, ['key-1', 'key-2'])
})

test('keys are tracked per path', async () => {
  const { post, keys } = poster([new TypeError('offline'), new TypeError('offline')])
  await post('/sessions/a/reply', 't', { user_qna: 'x' })
  await post('/sessions/b/reply', 't', { user_qna: 'x' })
  await post('/sessions/a/reply', 't', { user_qna: 'x' })
  assert.deepEqual(keys, ['key-1', 'key-2', 'key-1'])
})

test('an in-progress answer is retried with the same key', async () => {
  const { post, keys } = poster([IN_PROGRESS, IN_PROGRESS])
  const res = await post('/sessions/start', 't', { a: 1 })
  assert.equal(res.ok, true)
  assert.deepEqual(keys, ['key-1', 'key-1', 'key-1'])
})

test('in-progress retries are bounded and the key is kept', async () => {
  const { post, keys } = poster(Array(5).fill(IN_PROGRESS))
  const res = await post('/sessions/start', 't', { a: 1 })
  assert.equal(res.status, 409)
  assert.equal(keys.length, 5)
  await post('/sessions/start', 't', { a: 1 })
  assert.equal(keys.at(-1), 'key-1')
})

const problem = (status, data) => errorMessage({ status, data }, 'fallback')

test('credit problems have their own messages', () => {
  assert.equal(
    problem(402, { code: 'INSUFFICIENT_CREDITS', credits_required: 8, credits_available: 3 }),
    'You need 8 credits, you have 3.',
  )
  assert.equal(
    problem(409, { code: 'PRICE_CHANGED', price: 13 }),
    'Price updated to 13 credits — confirm?',
  )
  assert.equal(
    problem(429, { code: 'DAILY_LIMIT_REACHED', retry_after: 7201 }),
    'Daily limit reached — try again in 3h.',
  )
  assert.equal(
    problem(429, { code: 'DAILY_LIMIT_REACHED', retry_after: 90 }),
    'Daily limit reached — try again in 2m.',
  )
})

test('other responses use a string detail, else the fallback', () => {
  assert.equal(problem(400, { detail: 'Too short' }), 'Too short')
  assert.equal(problem(422, { detail: [{ msg: 'bad' }] }), 'fallback')
  assert.equal(problem(502, {}), 'fallback')
  assert.match(problem(0, {}), /Could not reach the server/)
})

test('the cancel notice reports what came back', () => {
  assert.equal(
    cancelNotice({ status: 'cancelled', credits_returned: 6 }),
    'Cancelled. 6 credits returned.',
  )
  assert.equal(cancelNotice({ status: 'cancelled' }), 'Cancelled.')
  assert.match(cancelNotice({ status: 'cancelling' }), /^Cancelling/)
})

test('the cancel warning names what each pause keeps', () => {
  assert.match(cancelWarning('awaiting_hitl'), /analysis fee of 2 credits/)
  assert.match(cancelWarning('awaiting_cover_letter_options'), /half the price, rounded up/)
  assert.match(cancelWarning('awaiting_cover_letter_options'), /will not get the CV/)
})

test('cancel sends a key and reuses it after a network error', async () => {
  const { post, keys } = poster([new TypeError('offline')])
  await post('/sessions/a/cancel', 't')
  await post('/sessions/a/cancel', 't')
  assert.deepEqual(keys, ['key-1', 'key-1'])
})

test('default keys work without randomUUID and match the server pattern', async (t) => {
  const real = globalThis.crypto
  // Outside a secure context only getRandomValues exists.
  const insecure = { getRandomValues: (bytes) => real.getRandomValues(bytes) }
  Object.defineProperty(globalThis, 'crypto', { value: insecure, configurable: true })
  t.onTestFinished(() => Object.defineProperty(globalThis, 'crypto', { value: real, configurable: true }))
  const keys = []
  const post = createIdempotentPoster({
    send: async (path, token, body, headers) => {
      keys.push(headers['Idempotency-Key'])
      return OK
    },
  })
  await post('/sessions/start', 't', { a: 1 })
  await post('/sessions/start', 't', { a: 1 })
  for (const key of keys) assert.match(key, /^[A-Za-z0-9-]{8,64}$/)
  assert.notEqual(keys[0], keys[1])
})
