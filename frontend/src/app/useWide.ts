import { useSyncExternalStore } from 'react';

const QUERY = '(min-width: 768px)';

function subscribe(change: () => void) {
  const list = window.matchMedia(QUERY);
  list.addEventListener('change', change);
  return () => list.removeEventListener('change', change);
}

/** True from the md breakpoint, where the navigation becomes a side bar. */
export const useWide = () => useSyncExternalStore(subscribe, () => window.matchMedia(QUERY).matches);
