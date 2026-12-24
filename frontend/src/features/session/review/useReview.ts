import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../../../api/errors';
import type { Line } from '../../../api/resultContract';
import type { useResult } from '../result/useResult';

export type Choice = { decision: 'rejected' | 'edited' | 'removed'; text?: string } | null;
const SAVE_AFTER_MS = 800;

/** Decisions show at once and are sent together, one request at a time. */
export function useReview(save: ReturnType<typeof useResult>['save']) {
  const [pending, setPending] = useState<Record<string, Choice>>({});
  const waiting = useRef(pending);
  const { mutate, reset, isPending, error } = save;

  const flush = useCallback(() => {
    const lines = waiting.current;
    if (!Object.keys(lines).length) return;
    mutate(
      { lines },
      {
        onSuccess: () => {
          // Anything decided again while this was on its way still has to go.
          waiting.current = Object.fromEntries(Object.entries(waiting.current).filter(([id, c]) => lines[id] !== c));
          setPending(waiting.current);
        },
      },
    );
  }, [mutate]);

  // Sent a moment after the last decision; after a failure the person says when to try again.
  useEffect(() => {
    if (isPending || error || !Object.keys(pending).length) return undefined;
    const timer = setTimeout(flush, SAVE_AFTER_MS);
    return () => clearTimeout(timer);
  }, [pending, isPending, error, flush]);

  const decide = (changes: Record<string, Choice>) => {
    waiting.current = { ...waiting.current, ...changes };
    setPending(waiting.current);
    if (error) reset();
  };

  // Leaving the screen sends what is still waiting.
  useEffect(() => () => flush(), [flush]);

  const unsaved = Object.keys(pending).length > 0;
  useEffect(() => {
    if (!unsaved) return undefined;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [unsaved]);

  const chosen = (line: Line) => {
    const local = pending[line.id];
    if (local !== undefined) {
      const text = local === null ? line.after : local.decision === 'edited' ? (local.text ?? '') : local.decision === 'rejected' ? line.before : null;
      return { decision: local?.decision ?? 'accepted', text };
    }
    return { decision: line.decision ?? 'accepted', text: line.text };
  };

  const conflict = error instanceof ApiError && error.code === 'REVIEW_CONFLICT';
  return { chosen, decide, retry: flush, unsaved, saving: isPending, failure: error, conflict };
}
export type Review = ReturnType<typeof useReview>;
