import { useQuery } from '@tanstack/react-query';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';

export function useSessions() {
  const { api } = useServices();
  const { userId } = useAuth();
  return useQuery({ queryKey: ['sessions', userId], queryFn: api.getSessions, enabled: !!userId });
}
