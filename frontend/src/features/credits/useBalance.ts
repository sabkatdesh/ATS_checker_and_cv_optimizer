import { useQuery } from '@tanstack/react-query';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';

export function useBalance() {
  const { api } = useServices();
  const { userId } = useAuth();
  return useQuery({ queryKey: ['balance', userId], queryFn: api.getBalance, enabled: !!userId });
}
