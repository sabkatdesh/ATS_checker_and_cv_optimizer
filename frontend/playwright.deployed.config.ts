import { defineConfig, devices } from '@playwright/test';

/** Runs against a deployed site: SMOKE_APP_ORIGIN names it. Nothing is started here. */
export default defineConfig({
  testDir: './e2e/deployed',
  timeout: 60_000,
  retries: 1,
  reporter: 'line',
  use: { baseURL: process.env.SMOKE_APP_ORIGIN, ...devices['Pixel 7'] },
});
