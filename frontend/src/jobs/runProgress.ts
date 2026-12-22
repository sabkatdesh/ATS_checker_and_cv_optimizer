import i18n from '../i18n/index.ts';
import { cancelNotice, cancelledNotice, type Refund } from './cancelText.ts';

// Stage keys come from NODE_STAGES in app/pipeline/hooks.py.
export const STAGES = ['analysis', 'questions', 'rewrite', 'verify', 'cover_letter'] as const;

// Which of the four progress steps a stage belongs to (-1: none).
const STEP_OF: Record<string, number> = { analysis: 1, questions: 1, rewrite: 3, verify: 3, cover_letter: 3 };
export const stageStep = (stage: string) => STEP_OF[stage] ?? -1;

export function stageLabel(stage: string | null) {
  if (!stage) return i18n.t('jobs:stage.starting');
  const known = STAGES.find((s) => s === stage);
  if (known) return i18n.t(`jobs:stage.${known}`);
  const text = stage.replace(/_/g, ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
}

// 202 means the worker is still stopping, so the refund comes later with the `cancelled` event.
export function stopOutcome({ ok, status, data }: { ok: boolean; status: number; data: { refund?: Refund | null } }) {
  if (ok && status === 202) return { wait: true, notice: cancelNotice({ status: 'cancelling' }) };
  if (ok) return { wait: false, notice: cancelledNotice(data.refund) };
  return null;
}
