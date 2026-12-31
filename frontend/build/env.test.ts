import { checkBuildEnv } from './env.ts';

const good = {
  VITE_APP_ENV: 'production',
  VITE_API_URL: 'https://api.example.test',
  VITE_SUPABASE_URL: 'https://abc.supabase.co',
  VITE_SUPABASE_ANON_KEY: 'sb_publishable_abc',
  VITE_TURNSTILE_SITE_KEY: '0x4AAAAAAAabc',
  VITE_SENTRY_DSN: 'https://key@o1.ingest.sentry.io/2',
  VITE_LEGAL_OPERATOR: 'A Person',
  VITE_LEGAL_EMAIL: 'help@example.test',
};
const jwt = (role: string) => `x.${Buffer.from(JSON.stringify({ role })).toString('base64url')}.y`;

it('accepts a complete production build and leaves local builds alone', () => {
  expect(checkBuildEnv(good)).toEqual([]);
  expect(checkBuildEnv({})).toEqual([]);
});

it('names every missing value', () => {
  const problems = checkBuildEnv({ VITE_APP_ENV: 'staging' });
  expect(problems.join()).toContain('VITE_API_URL is missing');
  expect(problems.join()).toContain('VITE_SUPABASE_ANON_KEY is missing');
});

it.each([
  ['VITE_API_URL', 'http://api.example.test', 'must be https'],
  ['VITE_API_URL', 'https://localhost:8000', 'points at this computer'],
  ['VITE_SUPABASE_URL', 'https://127.0.0.1', 'points at this computer'],
  ['VITE_TURNSTILE_SITE_KEY', '1x00000000000000000000AA', 'test key'],
  ['VITE_SUPABASE_ANON_KEY', 'sb_secret_abc', 'secret key'],
  ['VITE_SUPABASE_ANON_KEY', jwt('service_role'), 'secret key'],
])('refuses %s = %s', (name, value, reason) => {
  const problems = checkBuildEnv({ ...good, [name]: value });
  expect(problems).toHaveLength(1);
  expect(problems[0]).toContain(`${name} ${reason}`);
  expect(problems[0]).not.toContain(value);
});

it('accepts the older public anon token', () => {
  expect(checkBuildEnv({ ...good, VITE_SUPABASE_ANON_KEY: jwt('anon') })).toEqual([]);
});
