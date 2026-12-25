import { expect, test } from '@playwright/test';
import { finishCv } from './helpers';

test('no CV text or token is left in storage, caches, the console or the address bar', async ({ page }) => {
  const seen: string[] = [];
  page.on('console', (m) => seen.push(m.text()));
  page.on('framenavigated', (f) => seen.push(f.url()));
  await finishCv(page);
  await page.getByRole('tab', { name: /Changes/ }).click();
  const kept = await page.evaluate(async () => {
    const own = Object.entries(localStorage).filter(([k]) => k !== 'cvo.auth' /* the sign-in itself */);
    const cached = [];
    for (const name of await caches.keys()) for (const r of await (await caches.open(name)).keys()) cached.push(r.url);
    return JSON.stringify({ own, session: Object.entries(sessionStorage), cached });
  });
  for (const text of [kept, ...seen]) {
    expect(text).not.toContain('Jane Example');
    expect(text).not.toContain('senior Python engineer');
    expect(text).not.toContain('eyJ');
  }
});
