import { useEffect, useState } from 'react';
import { useBlocker } from 'react-router';

/**
 * Text typed but not saved. Held above the tabs, so switching tabs loses nothing and
 * leaving the page asks first.
 */
export function useLetterDraft() {
  const [draft, setDraft] = useState<string | null>(null);
  const unsaved = draft !== null;
  const blocker = useBlocker(unsaved);
  useEffect(() => {
    if (!unsaved) return undefined;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [unsaved]);
  return { draft, setDraft, blocker };
}
export type LetterDraft = ReturnType<typeof useLetterDraft>;
