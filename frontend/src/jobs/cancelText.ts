// Wording around stopping a run. What is kept mirrors app/config/pricing.yaml.
import i18n from '../i18n/index.ts';

export interface Refund {
  captured: number;
  released: number;
}

export function cancelWarning(pausedStatus: string) {
  const kept = i18n.t(
    pausedStatus === 'awaiting_cover_letter_options' ? 'jobs:cancel.keptLetter' : 'jobs:cancel.keptAnalysis',
  );
  return i18n.t('jobs:cancel.prompt', { kept });
}

export function cancelNotice(data: { status?: string; credits_returned?: number | null }) {
  if (data.status === 'cancelling') return i18n.t('jobs:cancel.stopping');
  if (data.credits_returned == null) return i18n.t('jobs:cancel.done');
  return i18n.t('jobs:cancel.returned', { count: data.credits_returned });
}

export const stopWarning = () => i18n.t('jobs:cancel.stopRunning');

export function cancelledNotice(refund: Refund | null | undefined) {
  if (!refund) return i18n.t('jobs:cancel.done');
  if (!refund.released) return i18n.t('jobs:cancel.none');
  return i18n.t('jobs:cancel.returned', { count: refund.released });
}
