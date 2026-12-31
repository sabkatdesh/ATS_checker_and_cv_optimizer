import { contentSecurityPolicy, headersFile } from './csp.ts';

const env = { VITE_API_URL: 'https://api.example.test/v1', VITE_SUPABASE_URL: 'https://abc.supabase.test' };

it('allows only this site, the two services and the captcha', () => {
  const policy = contentSecurityPolicy(env);
  expect(policy).toContain("default-src 'self'");
  expect(policy).toContain("connect-src 'self' https://api.example.test https://abc.supabase.test");
  expect(policy).toContain("script-src 'self' https://challenges.cloudflare.com");
  expect(policy).toContain("object-src 'none'");
  expect(policy).not.toContain('unsafe-eval');
  expect(policy.match(/script-src[^;]*/)![0]).not.toContain('unsafe-inline');
});

it('needs no extra origin when the API is on the same site', () => {
  expect(contentSecurityPolicy({ VITE_API_URL: '/api' })).toContain("connect-src 'self';");
});

it('writes the headers for static hosting', () => {
  expect(headersFile(env)).toMatch(/^\/\*\n {2}Content-Security-Policy: default-src/);
  expect(headersFile(env)).toContain('X-Content-Type-Options: nosniff');
});

it('lets thumbnails load from the API origin', () => {
  expect(contentSecurityPolicy(env).match(/img-src[^;]*/)![0]).toContain('https://api.example.test');
});

it('lets error reports reach Sentry and keeps the browser locked down', () => {
  const file = headersFile({ ...env, VITE_SENTRY_DSN: 'https://key@o1.ingest.sentry.test/2' });
  expect(file).toContain('https://o1.ingest.sentry.test');
  expect(file).not.toContain('key@');
  expect(file).toContain('Strict-Transport-Security: max-age=31536000');
  expect(file).toContain('Permissions-Policy: camera=(), microphone=(), geolocation=()');
  expect(file).toContain('Cross-Origin-Opener-Policy: same-origin');
  for (const line of file.split('\n')) expect(line.length).toBeLessThan(2000);
});
