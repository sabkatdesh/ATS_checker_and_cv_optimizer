import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useServices } from '../../../app/context';

/**
 * Switch a finished CV to another template. The API client keeps one Idempotency-Key per
 * (session, template) until a switch succeeds, so a retry after a dropped connection never
 * charges twice.
 */
export function useSwitchTemplate(sessionId: string) {
  const { api } = useServices();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: ({ templateId, accent }: { templateId: string; accent?: string }) =>
      api.switchTemplate(sessionId, templateId, { accent }),
    onSuccess: () => {
      void queries.invalidateQueries({ queryKey: ['session'] });
      void queries.invalidateQueries({ queryKey: ['result'] });
      void queries.invalidateQueries({ queryKey: ['sessions'] });
      void queries.invalidateQueries({ queryKey: ['balance'] });
      void queries.invalidateQueries({ queryKey: ['preview', sessionId] });
    },
  });
}
