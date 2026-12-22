import { QueryClientProvider } from '@tanstack/react-query';
import { useState } from 'react';
import { RouterProvider } from 'react-router';
import type { createBrowserRouter } from 'react-router';
import { AuthProvider } from '../auth/AuthProvider';
import { OfflineBanner } from '../components/state/OfflineBanner';
import { ServicesContext } from './context';
import { DEFAULT_FLAGS, FlagsContext, type Flags } from './flags';
import { createQueryClient } from './queryClient';
import type { Services } from './services';

interface Props {
  router: ReturnType<typeof createBrowserRouter>;
  services: Services;
  flags?: Partial<Flags>;
}

export function App({ router, services, flags }: Props) {
  const [queries] = useState(createQueryClient);
  return (
    <ServicesContext value={services}>
      <QueryClientProvider client={queries}>
        <AuthProvider>
          <FlagsContext value={{ ...DEFAULT_FLAGS, ...flags }}>
            <OfflineBanner />
            <RouterProvider router={router} />
          </FlagsContext>
        </AuthProvider>
      </QueryClientProvider>
    </ServicesContext>
  );
}
