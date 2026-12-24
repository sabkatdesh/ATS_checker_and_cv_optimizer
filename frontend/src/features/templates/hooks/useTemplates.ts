import { useQuery } from '@tanstack/react-query';
import { useServices } from '../../../app/context';

/** The twelve templates. They change only with a release, so an hour is safe. */
export function useTemplates() {
  const { api } = useServices();
  return useQuery({ queryKey: ['templates'], queryFn: api.getTemplates, staleTime: 60 * 60_000 });
}
