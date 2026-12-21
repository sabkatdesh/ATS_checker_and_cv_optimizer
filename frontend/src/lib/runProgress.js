// Wording and outcomes for the running screen and the Stop button in HomeTab.
import { cancelledNotice, cancelNotice } from './cancelText.js'

// Stage keys come from NODE_STAGES in app/pipeline/hooks.py.
const STAGES = {
  analysis: 'Analysing your profile against the job',
  questions: 'Checking for gaps',
  rewrite: 'Rewriting and optimizing',
  verify: 'Verifying every claim',
  cover_letter: 'Writing the cover letter',
}

// Which of the running screen's four steps a stage belongs to (-1: none).
const STEP_OF = { analysis: 1, questions: 1, rewrite: 3, verify: 3, cover_letter: 3 }
export const stageStep = (stage) => STEP_OF[stage] ?? -1

export function stageLabel(stage) {
  if (!stage) return 'Starting'
  if (STAGES[stage]) return STAGES[stage]
  const text = String(stage).replace(/_/g, ' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

// The answer to POST /jobs/{id}/cancel: 202 means the worker is still stopping, so the
// refund text comes later from the `cancelled` event; 200 carries it already.
export function stopOutcome({ ok, status, data }) {
  if (ok && status === 202) return { wait: true, notice: cancelNotice({ status: 'cancelling' }) }
  if (ok) return { wait: false, notice: cancelledNotice(data.refund) }
  return null
}
