import { useSyncExternalStore } from 'react';
import { useTranslation } from 'react-i18next';

function subscribe(change: () => void) {
  window.addEventListener('online', change);
  window.addEventListener('offline', change);
  return () => {
    window.removeEventListener('online', change);
    window.removeEventListener('offline', change);
  };
}

export function OfflineBanner() {
  const { t } = useTranslation();
  // Tracked from the events: navigator.onLine alone does not change in tests or some webviews.
  const online = useSyncExternalStore(subscribe, () => lastKnown);
  return (
    <div aria-live="polite">
      {!online && <p className="m-0 bg-highlight-ai px-4 py-2 text-center font-semibold text-text">{t('offline')}</p>}
    </div>
  );
}

let lastKnown = typeof navigator === 'undefined' ? true : navigator.onLine;
window.addEventListener('online', () => (lastKnown = true));
window.addEventListener('offline', () => (lastKnown = false));
