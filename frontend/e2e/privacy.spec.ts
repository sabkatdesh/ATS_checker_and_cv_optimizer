import { expect, test } from '@playwright/test';
import { go, signIn, startCv } from './helpers';

const ALLOWED = /^(cvo\.(auth|theme|device_id|active_run\..*|bonus_claimed\..*)|cv_template|cv_accent)$/;

test.use({ serviceWorkers: 'allow' });

test('a full session leaves no CV, job post or token where it should not be', async ({ page }) => {
  const logged: string[] = [];
  const violations: string[] = [];
  page.on('console', (m) => {
    logged.push(m.text());
    if (/Content Security Policy/i.test(m.text())) violations.push(m.text());
  });
  const urls: string[] = [];
  page.on('request', (r) => urls.push(r.url()));

  const email = await signIn(page);
  await startCv(page);
  await expect(page.getByRole('link', { name: 'Download CV' })).toBeVisible({ timeout: 30_000 });
  await go(page, '/profile', 'Profile');
  await expect(page.getByLabel('Full name')).toHaveValue('Nusrat Jahan');

  const stored = await page.evaluate(async () => {
    const cached: string[] = [];
    for (const name of await caches.keys()) {
      for (const request of await (await caches.open(name)).keys()) cached.push(request.url);
    }
    return {
      local: Object.entries(localStorage),
      session: JSON.stringify(sessionStorage),
      databases: (await indexedDB.databases()).map((d) => d.name ?? ''),
      cached,
    };
  });

  for (const [key, value] of stored.local) {
    expect(key).toMatch(ALLOWED);
    if (key !== 'cvo.auth') expect(value).not.toMatch(/Nusrat|Relationship Manager|eyJ/);
    expect(value).not.toMatch(/Relationship Manager/);
  }
  expect(stored.session).toBe('{}');
  expect(stored.databases.filter((n) => !n.startsWith('workbox'))).toEqual([]);
  expect(stored.cached.filter((u) => /\/api\/|:4190/.test(u))).toEqual([]);
  expect(logged.join('\n')).not.toMatch(new RegExp(`Nusrat|Relationship Manager|eyJ|${email.replace('+', '\\+')}`));
  expect(urls.join('\n')).not.toMatch(/Nusrat|Relationship%20Manager|eyJ|%40example|@example/);
  expect(violations).toEqual([]);

  await go(page, '/settings', 'Settings');
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByRole('heading', { level: 1, name: /right words/ })).toBeVisible();
  const left = await page.evaluate(() => Object.keys(localStorage));
  expect(left.filter((k) => k === 'cvo.auth' || k.startsWith('cvo.active_run'))).toEqual([]);
});
