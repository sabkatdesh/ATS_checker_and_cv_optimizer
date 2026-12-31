import type { Plugin } from 'vite';

type Env = Record<string, string | undefined>;

const origin = (url: string | undefined) => (url?.startsWith('http') ? new URL(url).origin : null);

export function contentSecurityPolicy(env: Env) {
  const supabase = origin(env.VITE_SUPABASE_URL);
  // Only the origin of the address: the key in it is not part of a policy.
  const sentry = origin(env.VITE_SENTRY_DSN);
  const connect = ["'self'", origin(env.VITE_API_URL), supabase, sentry].filter(Boolean).join(' ');
  return [
    "default-src 'self'",
    "script-src 'self' https://challenges.cloudflare.com",
    'frame-src https://challenges.cloudflare.com',
    `connect-src ${connect}`,
    ['img-src', "'self'", 'data:', 'blob:', origin(env.VITE_API_URL), supabase].filter(Boolean).join(' '),
    "font-src 'self'",
    // The dialog library sets style attributes.
    "style-src 'self' 'unsafe-inline'",
    "object-src 'none'",
    "base-uri 'none'",
    "frame-ancestors 'none'",
    "form-action 'self'",
  ].join('; ');
}

const headers = (env: Env) => ({
  'Content-Security-Policy': contentSecurityPolicy(env),
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'strict-origin-when-cross-origin',
  'Strict-Transport-Security': 'max-age=31536000',
  'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
  'Cross-Origin-Opener-Policy': 'same-origin',
});

export const headersFile = (env: Env) =>
  `/*\n${Object.entries(headers(env)).map(([k, v]) => `  ${k}: ${v}`).join('\n')}\n`;

/** `vite preview` sends the same headers that static hosting will, so tests run under them. */
export function securityHeaders(env: Env): Plugin {
  return {
    name: 'security-headers',
    config: () => ({ preview: { headers: headers(env) } }),
    generateBundle() {
      this.emitFile({ type: 'asset', fileName: '_headers', source: headersFile(env) });
    },
  };
}
