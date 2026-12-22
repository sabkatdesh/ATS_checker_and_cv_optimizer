export type AuthLink = { kind: 'error'; reason: 'expired' | 'denied' } | { kind: 'recovery' } | { kind: 'signup' } | null;

/** Read before the auth client starts, because the client clears the hash. */
export function parseAuthLink(url: URL): AuthLink {
  if (!url.pathname.startsWith('/auth/callback')) return null;
  const hash = new URLSearchParams(url.hash.replace(/^#/, ''));
  const get = (key: string) => hash.get(key) ?? url.searchParams.get(key);
  if (get('error_code') === 'otp_expired') return { kind: 'error', reason: 'expired' };
  if (get('error')) return { kind: 'error', reason: 'denied' };
  if (get('type') === 'recovery') return { kind: 'recovery' };
  if (get('type') === 'signup') return { kind: 'signup' };
  return null;
}
