import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError } from '../../../api/errors';
import type { Result } from '../../../api/resultContract';
import { useServices } from '../../../app/context';
import { useAuth } from '../../../auth/auth';

export interface ReviewChange {
  lines?: Record<string, { decision: string; text?: string } | null>;
  claims?: Record<string, 'kept' | 'removed' | null>;
}

export function useResult(sessionId: string) {
  const { api } = useServices();
  const { userId } = useAuth();
  const queries = useQueryClient();
  const key = ['result', userId, sessionId];
  const query = useQuery({ queryKey: key, queryFn: () => api.getResult(sessionId), enabled: !!userId });
  const save = useMutation({
    // Saves go one at a time, so each carries the revision the last one made.
    scope: { id: `review-${sessionId}` },
    mutationFn: (change: ReviewChange) => api.saveReview(sessionId, { rev: queries.getQueryData<Result>(key)!.rev, ...change }),
    onSuccess: (result) => {
      queries.setQueryData(key, result);
      void queries.invalidateQueries({ queryKey: ['preview', sessionId] });
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === 'REVIEW_CONFLICT') void queries.invalidateQueries({ queryKey: key });
    },
  });
  return { query, save };
}
