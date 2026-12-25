import { defineConfig, devices } from '@playwright/test';

// The built app against the real API, pipeline and renderer, with a fake model.
const env = {
  VITE_API_URL: '/api',
  VITE_SUPABASE_URL: 'http://localhost:4191',
  VITE_SUPABASE_ANON_KEY: 'public-anon-key',
  API_PROXY_TARGET: 'http://localhost:4191',
};
const channel = process.env.CI ? undefined : 'msedge';

export default defineConfig({
  testDir: 'e2e/real',
  timeout: 90_000,
  expect: { timeout: 20_000 },
  workers: 2,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never', outputFolder: 'playwright-report-real' }]] : 'list',
  use: { baseURL: 'http://localhost:4180', channel, serviceWorkers: 'block', trace: 'retain-on-failure' },
  projects: [
    { name: 'phone', use: { ...devices['Pixel 7'], viewport: { width: 390, height: 844 } } },
    { name: 'desktop', use: { viewport: { width: 1280, height: 800 } } },
  ],
  webServer: [
    { command: 'uv run python -m tests.e2e_server.app', cwd: '..', url: 'http://localhost:4191/templates', reuseExistingServer: false, timeout: 180_000 },
    { command: 'npm run build && npm run preview', url: 'http://localhost:4180', reuseExistingServer: false, env, timeout: 180_000 },
  ],
});
