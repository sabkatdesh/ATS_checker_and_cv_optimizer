import { QueryClient } from '@tanstack/react-query';
import { ApiError } from '../api/errors';

const retriable = (error: unknown) =>
  error instanceof ApiError && (error.kind === 'network' || error.kind === 'timeout' || error.status >= 500);

export const createQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      // In memory only: nothing from the API is ever persisted.
      queries: { retry: (count, error) => count < 2 && retriable(error), gcTime: 5 * 60_000, staleTime: 15_000, networkMode: 'always' },
      mutations: { retry: false, networkMode: 'always' },
    },
  });
