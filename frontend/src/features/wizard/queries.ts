import { useQuery } from '@tanstack/react-query';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';

export function useProfile() {
  const { api } = useServices();
  const { userId } = useAuth();
  return useQuery({ queryKey: ['profile', userId], queryFn: () => api.getProfile(), enabled: !!userId });
}
