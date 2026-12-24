import { useInfiniteQuery } from '@tanstack/react-query';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';

export function useSessionPages() {
  const { api } = useServices();
  const { userId } = useAuth();
  return useInfiniteQuery({
    queryKey: ['sessions', userId, 'pages'],
    queryFn: ({ pageParam }) => api.getSessionPage(pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    select: (data) => data.pages.flatMap((page) => page.sessions),
    enabled: !!userId,
  });
}
