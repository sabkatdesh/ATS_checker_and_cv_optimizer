// User-facing text for a failed API response ({ status, data }). `data` is problem+json
// (code, detail, extras), a plain { detail } body, or empty.

function waitText(seconds) {
  if (seconds >= 3600) return `${Math.ceil(seconds / 3600)}h`
  return `${Math.max(1, Math.ceil(seconds / 60))}m`
}

const BY_CODE = {
  INSUFFICIENT_CREDITS: (d) =>
    d.credits_required != null
      ? `You need ${d.credits_required} credits, you have ${d.credits_available}.`
      : 'You do not have enough credits for this.',
  PRICE_CHANGED: (d) => `Price updated to ${d.price} credits — confirm?`,
  DAILY_LIMIT_REACHED: (d) => `Daily limit reached — try again in ${waitText(d.retry_after)}.`,
  IDEMPOTENCY_IN_PROGRESS: () =>
    'Your previous request is still being processed. Try again in a moment.',
}

export function errorMessage({ status, data }, fallback) {
  if (status === 0) return 'Could not reach the server. Check your connection and try again.'
  if (BY_CODE[data.code]) return BY_CODE[data.code](data)
  // FastAPI validation errors carry a list in `detail`, which is not text to show.
  return typeof data.detail === 'string' && data.detail ? data.detail : fallback
}
