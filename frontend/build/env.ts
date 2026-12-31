/** A staging or production build with a missing or unsafe value fails instead of shipping. */
import type { Plugin } from 'vite';

type Env = Record<string, string | undefined>;

const REQUIRED = [
  'VITE_API_URL',
  'VITE_SUPABASE_URL',
  'VITE_SUPABASE_ANON_KEY',
  'VITE_TURNSTILE_SITE_KEY',
  'VITE_SENTRY_DSN',
  'VITE_LEGAL_OPERATOR',
  'VITE_LEGAL_EMAIL',
];
const URLS = ['VITE_API_URL', 'VITE_SUPABASE_URL', 'VITE_SENTRY_DSN'];
const LOCAL = /^(localhost|127\.|0\.0\.0\.0|\[::1\])/;
// Cloudflare's public test keys: they pass or fail everyone.
const TEST_CAPTCHA = /^[123]x0{10}/;

function isSecret(key: string) {
  if (key.startsWith('sb_secret_')) return true;
  const payload = key.split('.')[1];
  if (!payload) return false;
  try {
    return (JSON.parse(Buffer.from(payload, 'base64url').toString()) as { role?: string }).role === 'service_role';
  } catch {
    return false;
  }
}

/** Names and reasons only: a value is never printed. */
export function checkBuildEnv(env: Env): string[] {
  if (env.VITE_APP_ENV !== 'staging' && env.VITE_APP_ENV !== 'production') return [];
  const problems = REQUIRED.filter((name) => !env[name]).map((name) => `${name} is missing`);
  for (const name of URLS) {
    const value = env[name];
    if (!value) continue;
    if (!value.startsWith('https://')) problems.push(`${name} must be https`);
    else if (LOCAL.test(new URL(value).host)) problems.push(`${name} points at this computer`);
  }
  if (TEST_CAPTCHA.test(env.VITE_TURNSTILE_SITE_KEY ?? '')) problems.push('VITE_TURNSTILE_SITE_KEY test key');
  if (isSecret(env.VITE_SUPABASE_ANON_KEY ?? '')) problems.push('VITE_SUPABASE_ANON_KEY secret key');
  return problems;
}

export function buildEnvGuard(env: Env): Plugin {
  return {
    name: 'build-env-guard',
    apply: 'build',
    buildStart() {
      const problems = checkBuildEnv(env);
      if (problems.length) this.error(`Unsafe build settings:\n- ${problems.join('\n- ')}`);
    },
  };
}
