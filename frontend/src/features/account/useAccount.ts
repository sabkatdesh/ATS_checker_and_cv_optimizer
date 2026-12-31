import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';

export function useAccount() {
  const { api } = useServices();
  const { userId } = useAuth();
  const client = useQueryClient();
  const key = ['account', userId];
  const query = useQuery({ queryKey: key, queryFn: api.getAccount, enabled: !!userId });
  const refresh = () => client.invalidateQueries({ queryKey: key });
  return {
    query,
    accept: useMutation({ mutationFn: (version: string) => api.acceptTerms(version), onSuccess: refresh }),
    remove: useMutation({ mutationFn: api.deleteAccount, onSuccess: refresh }),
    keep: useMutation({ mutationFn: api.keepAccount, onSuccess: refresh }),
    export: useMutation({ mutationFn: api.exportData }),
  };
}
