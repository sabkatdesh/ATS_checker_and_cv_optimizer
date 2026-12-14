// Wording around cancelling a paused run. What is kept mirrors the refund rules in
// app/config/pricing.yaml; the API does not expose them.

export function cancelWarning(pausedStatus) {
  const kept = pausedStatus === 'awaiting_cover_letter_options'
    ? 'You will not get the CV or the cover letter. It is already rewritten, so only half the price, rounded up, is returned.'
    : 'The analysis is done, so an analysis fee of 2 credits is kept.'
  return `Cancel this CV? ${kept}`
}

// `data` is the 2xx body of POST /sessions/{id}/cancel.
export function cancelNotice(data) {
  if (data.status === 'cancelling') {
    return 'Cancelling — unused credits come back when the run stops.'
  }
  if (data.credits_returned == null) return 'Cancelled.'
  return `Cancelled. ${data.credits_returned} credits returned.`
}
