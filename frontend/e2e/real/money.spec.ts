import { expect, test } from '@playwright/test';
import { balance, JD, runs, signIn, startButton, toPrice } from './helpers';

test('a double click makes one CV and one charge', async ({ page }) => {
  await signIn(page, 'slow');
  await toPrice(page, JD);
  await startButton(page).dblclick();
  await expect(page.getByRole('button', { name: 'Skip all' })).toBeVisible({ timeout: 45_000 });
  expect(await balance(page)).toBe(92);
  expect(await runs(page)).toBe(1);
});

test('too few credits starts nothing', async ({ page }) => {
  await signIn(page, 'poor');
  await toPrice(page, JD);
  await expect(page.getByRole('button', { name: /^Make my CV/ })).toBeDisabled();
  await expect(page.getByText(/You need 5 more credits/)).toBeVisible();
  expect(await runs(page)).toBe(0);
});

test('Stop returns what it showed, and the balance agrees', async ({ page }) => {
  await signIn(page, 'slow');
  await toPrice(page, JD);
  await startButton(page).click();
  await page.getByRole('button', { name: 'Stop', exact: true }).click();
  const confirm = page.getByRole('dialog').getByRole('button', { name: /Stop and get \d+ back/ });
  const shown = Number((await confirm.innerText()).match(/\d+/)![0]);
  await confirm.click();
  const returned = page.getByText(/\d+ credits? returned/).first();
  await expect(returned).toBeVisible({ timeout: 45_000 });
  const got = Number((await returned.innerText()).match(/\d+/)![0]);
  expect(got).toBeLessThanOrEqual(shown);
  expect(await balance(page)).toBe(92 + got);
});

test('a reload shows the same questions, and a failure returns everything', async ({ page }) => {
  await signIn(page);
  await toPrice(page, JD);
  await startButton(page).click();
  await expect(page.getByLabel(/Kubernetes/)).toBeVisible({ timeout: 45_000 });
  await page.reload();
  await expect(page.getByLabel(/Kubernetes/)).toBeVisible();

  await page.context().clearCookies();
  await page.evaluate(() => localStorage.clear());
  await signIn(page, 'llm-fails');
  await toPrice(page, JD);
  await startButton(page).click();
  await expect(page.getByText('8 credits returned.').first()).toBeVisible({ timeout: 45_000 });
  expect(await balance(page)).toBe(100);
});
