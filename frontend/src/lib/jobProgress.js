// What the UI knows about a job, folded from its events (see app/domain/jobs/events.py).

export const initialProgress = {
  status: 'running',
  stage: null,
  pct: 0,
  events: [],
  questions: null, // only a non-empty question list is ever shown as a form
  refund: null,
  errorCode: null,
  warnings: [],
}

export function reduceProgress(state, ev) {
  const next = { ...state, events: [...state.events, ev] }
  const d = ev.data || {}
  switch (ev.type) {
    case 'stage':
      return { ...next, stage: d.stage, status: 'running' }
    case 'progress':
      return { ...next, stage: d.stage, pct: Math.max(state.pct, d.pct ?? 0), status: 'running' }
    case 'question':
      // The cover-letter options pause sends an empty list; /sessions status handles it.
      if (!Array.isArray(d.questions) || d.questions.length === 0) return next
      return { ...next, questions: d.questions, status: 'awaiting_input' }
    case 'warning':
      return { ...next, warnings: [...state.warnings, d.code] }
    case 'cancelling':
      return { ...next, status: 'cancelling' }
    case 'cancelled':
      return { ...next, status: 'cancelled', refund: d.refund ?? null }
    case 'done':
      return { ...next, status: 'succeeded', pct: 100 }
    case 'error':
      return { ...next, status: 'failed', errorCode: d.code ?? null, refund: d.refund ?? null }
    default:
      return next
  }
}

// openJobStream's onState values -> what the hook reports.
export function connectionOf(streamState) {
  if (streamState === 'reconnecting' || streamState === 'polling') return streamState
  if (streamState === 'auth' || streamState === 'notfound') return 'offline'
  return 'live'
}
