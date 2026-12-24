import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import type { Preview } from '../../../api/contract';
import { ApiError } from '../../../api/errors';
import { useServices } from '../../../app/context';

export interface PreviewParams {
  templateId: string;
  accent?: string;
  locale?: 'en' | 'bn';
  /** The review revision: an edit makes a new preview. */
  rev?: number;
}

/**
 * Page images of a session's CV in a template. A colour change waits `debounceMs` for the last
 * pick, so dragging through a palette makes one request. A failed or slow update never blanks
 * the page: `data` keeps the last good preview.
 */
export function usePreview(
  sessionId: string,
  params: PreviewParams,
  { debounceMs = 1000, enabled = true }: { debounceMs?: number; enabled?: boolean } = {},
) {
  const { api } = useServices();
  const [accent, setAccent] = useState(params.accent);
  useEffect(() => {
    const timer = setTimeout(() => setAccent(params.accent), debounceMs);
    return () => clearTimeout(timer);
  }, [params.accent, debounceMs]);

  const query = useQuery({
    queryKey: ['preview', sessionId, params.templateId, accent ?? null, params.locale ?? null, params.rev ?? 0],
    queryFn: ({ signal }) =>
      api.previewSession(sessionId, { template_id: params.templateId, accent, locale: params.locale }, signal),
    enabled,
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
    // A busy server (503) is worth a short wait; anything else is shown as it is.
    retry: (count, error) => error instanceof ApiError && error.status === 503 && count < 2,
    retryDelay: (count) => 1000 * (count + 1),
  });

  // Kept in state, set while rendering, so a failed update still has pages to show.
  const [lastGood, setLastGood] = useState<Preview | undefined>();
  if (query.data && !query.isPlaceholderData && query.data !== lastGood) setLastGood(query.data);

  // Page links are signed and run out: a picture that fails asks for new ones, once.
  const reloaded = useRef<string | null>(null);
  const { refetch } = query;
  const reloadOnce = () => {
    const id = query.data?.render_id;
    if (!id || reloaded.current === id) return;
    reloaded.current = id;
    void refetch();
  };

  return {
    reloadOnce,
    data: query.data ?? lastGood,
    lastGood,
    isUpdating: query.isFetching || accent !== params.accent,
    error: query.error,
  };
}
