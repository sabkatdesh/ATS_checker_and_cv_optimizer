import { defineConfig, devices } from '@playwright/test';

// The built app under its real security headers, against the contract mock server.
const env = { VITE_API_URL: '/api', VITE_SUPABASE_URL: 'http://localhost:4190', VITE_SUPABASE_ANON_KEY: 'public-anon-key' };
// Locally the installed Edge is used, so no browser has to be downloaded.
const channel = process.env.CI ? undefined : 'msedge';

export default defineConfig({
  testDir: 'e2e',
  testIgnore: ['real/**', 'deployed/**'],
  timeout: 60_000,
  fullyParallel: true,
  // More browsers than this exhaust a small laptop and fail for no reason.
  workers: 2,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: { baseURL: 'http://localhost:4180', channel, serviceWorkers: 'block', trace: 'retain-on-failure' },
  projects: [
    { name: 'phone', use: { ...devices['Pixel 7'], viewport: { width: 390, height: 844 } } },
    { name: 'desktop', use: { viewport: { width: 1280, height: 800 } } },
  ],
  webServer: [
    { command: 'node src/mocks/http.ts', url: 'http://localhost:4190/templates', reuseExistingServer: !process.env.CI, env: { MOCK_STEP_MS: '150' } },
    { command: 'npm run build && npm run preview', url: 'http://localhost:4180', reuseExistingServer: false, env: { ...env, API_PROXY_TARGET: 'http://localhost:4190' }, timeout: 180_000 },
  ],
});
