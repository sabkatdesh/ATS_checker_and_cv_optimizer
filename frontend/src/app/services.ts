import { createClient, type SupabaseClient } from '@supabase/supabase-js';
import { createApiClient, type GetToken } from '../api/client';
import { createApi, type Api } from '../api/endpoints';
import { parseAuthLink, type AuthLink } from '../auth/authLink';

export interface Services {
  supabase: SupabaseClient;
  api: Api;
  getToken: GetToken;
  apiUrl: string;
  fetchImpl: typeof fetch;
  link: AuthLink;
  callbackUrl: string;
  reportAuthLost(): void;
  onAuthLost(listener: () => void): () => void;
}

export function createServices({
  fetchImpl = (...args: Parameters<typeof fetch>) => fetch(...args),
  location = new URL(window.location.href),
}: { fetchImpl?: typeof fetch; location?: URL } = {}): Services {
  // Order matters: the link is read before the client consumes the URL.
  const link = parseAuthLink(location);
  const apiUrl = import.meta.env.VITE_API_URL || '/api';
  const supabase = createClient(
    import.meta.env.VITE_SUPABASE_URL || 'http://localhost:4190',
    import.meta.env.VITE_SUPABASE_ANON_KEY || 'public-anon-key',
    { auth: { storageKey: 'cvo.auth', persistSession: true, autoRefreshToken: true, flowType: 'implicit' }, global: { fetch: fetchImpl } },
  );
  const getToken: GetToken = async (options) => {
    const { data } = options?.forceRefresh
      ? await supabase.auth.refreshSession()
      : await supabase.auth.getSession();
    return data.session?.access_token ?? null;
  };
  const listeners = new Set<() => void>();
  const reportAuthLost = () => listeners.forEach((listener) => listener());
  const api = createApi(createApiClient({ baseUrl: apiUrl, getToken, onAuthLost: reportAuthLost, fetchImpl }));
  return {
    supabase, api, getToken, apiUrl, fetchImpl, link, reportAuthLost,
    callbackUrl: `${location.origin}/auth/callback`,
    onAuthLost: (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}
