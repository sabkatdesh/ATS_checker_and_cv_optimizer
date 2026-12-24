// Mounts the whole app in memory against the in-process mock server.
import { render } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';
import { App } from '../app/App';
import type { Flags } from '../app/flags';
import { routes } from '../app/router';
import { createServices } from '../app/services';
import { createMockServer } from '../mocks/server';

export const PASSWORD = 'test-password-1';
let servers: ReturnType<typeof createMockServer>[] = [];

afterEach(() => {
  servers.forEach((s) => s.close());
  servers = [];
  localStorage.clear();
});

interface Options {
  /** Sign this scenario in before the app mounts. */
  as?: string;
  flags?: Partial<Flags>;
  stepMs?: number;
  url?: string;
  offlineApi?: (path: string) => boolean;
  /** Holds a request back until the promise settles. */
  delayApi?: (path: string) => Promise<void> | undefined;
}

export async function renderApp(path: string, o: Options = {}) {
  const server = createMockServer({ stepMs: o.stepMs ?? 2 });
  servers.push(server);
  const requests: string[] = [];
  const startKeys: (string | null)[] = [];
  const startBodies: Record<string, unknown>[] = [];
  const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
    // jsdom's FormData is not the one Request understands, so an upload is handed over as it is.
    const form = init?.body instanceof FormData ? init.body : null;
    const request = new Request(input, form ? { ...init, body: undefined } : init);
    if (form) request.formData = async () => form;
    const url = new URL(request.url);
    requests.push(`${request.method} ${url.pathname}`);
    if (url.pathname === '/sessions/start') {
      startKeys.push(request.headers.get('idempotency-key'));
      startBodies.push((await request.clone().json()) as Record<string, unknown>);
    }
    if (o.offlineApi?.(url.pathname)) throw new TypeError('offline');
    await o.delayApi?.(url.pathname);
    return server.handle(request);
  }) as typeof fetch;
  const services = createServices({ fetchImpl, location: new URL(o.url ?? `http://localhost${path}`) });
  const email = o.as ? `${o.as}@example.test` : null;
  if (email) await services.supabase.auth.signInWithPassword({ email, password: PASSWORD });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const view = render(<App router={router} services={services} flags={o.flags} />);
  return { ...view, router, services, server, requests, startKeys, startBodies, user: userEvent.setup() };
}
