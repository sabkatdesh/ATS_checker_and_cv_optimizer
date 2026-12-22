import { expect, test } from '@playwright/test';
import { appendFile } from 'node:fs/promises';

test.use({ serviceWorkers: 'allow' });

test('the app opens without a network and says so', async ({ page, context }) => {
  await page.goto('/');
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.reload();
  await context.setOffline(true);
  await page.reload();
  await expect(page.getByRole('heading', { level: 1, name: /right words/ })).toBeVisible();
  // Some engines report offline only through the event.
  await page.evaluate(() => window.dispatchEvent(new Event('offline')));
  await expect(page.getByText('You are offline')).toBeVisible();
});

test('the manifest makes it installable', async ({ request }) => {
  const manifest = await (await request.get('/manifest.webmanifest')).json();
  expect(manifest).toMatchObject({ name: 'CV Optimizer', display: 'standalone', start_url: '/' });
  expect(manifest.icons.map((i: { sizes: string }) => i.sizes)).toEqual(['192x192', '512x512', '512x512']);
});

test('the offline copy leaves out code that is switched off', async ({ page }) => {
  await page.goto('/');
  await page.evaluate(() => navigator.serviceWorker.ready);
  const cached = await page.evaluate(async () => {
    const names = await caches.keys();
    const all = await Promise.all(names.map(async (n) => (await (await caches.open(n)).keys()).map((r) => r.url)));
    return all.flat();
  });
  expect(cached.some((url) => url.includes('LandingPage'))).toBe(true);
  expect(cached.filter((url) => url.includes('JobsPage'))).toEqual([]);
});

// One browser only: it rewrites the built worker to stand in for a new release.
test('updating in one tab never reloads a tab someone is typing in', async ({ context }, info) => {
  test.skip(info.project.name !== 'desktop', 'writes to the build output');
  const typing = await context.newPage();
  const other = await context.newPage();
  for (const page of [typing, other]) {
    await page.goto('/auth/sign-in');
    await page.evaluate(() => navigator.serviceWorker.ready);
    await page.reload();
  }
  await typing.getByLabel('Email').fill('half.typed@example.test');
  await appendFile(new URL('../dist/sw.js', import.meta.url), `\n// release ${Date.now()}\n`);
  await other.evaluate(async () => (await navigator.serviceWorker.getRegistration())?.update());
  await other.getByRole('button', { name: 'Update' }).click();
  // The other tab takes the new version; this one only offers it.
  await expect(typing.getByRole('button', { name: 'Update' })).toBeVisible();
  await typing.waitForTimeout(2000);
  await expect(typing.getByLabel('Email')).toHaveValue('half.typed@example.test');
});
