import { expect, test } from '@playwright/test';
import { balance, go, JD, runs, signIn, startButton, toPrice } from './helpers';
import { PASSWORD } from '../helpers';

test('the same form started in two tabs makes one CV', async ({ page, context }) => {
  await signIn(page, 'slow');
  const second = await context.newPage();
  await toPrice(page, JD);
  await toPrice(second, JD);
  await Promise.all([startButton(page).click(), startButton(second).click()]);
  await expect(page).toHaveURL(/\/sessions\//, { timeout: 45_000 });
  await expect(second).toHaveURL(new URL(page.url()).pathname, { timeout: 45_000 });
  expect(await balance(page)).toBe(92);
  expect(await runs(page)).toBe(1);
});

test('a second tab pressing Start later opens the same CV', async ({ page, context }) => {
  await signIn(page, 'slow');
  const second = await context.newPage();
  await toPrice(page, JD);
  await toPrice(second, JD);
  await startButton(page).click();
  await expect(page).toHaveURL(/\/sessions\//, { timeout: 45_000 });
  await startButton(second).click();
  await expect(second).toHaveURL(new URL(page.url()).pathname, { timeout: 45_000 });
  expect(await balance(page)).toBe(92);
  expect(await runs(page)).toBe(1);
});

test('questions left too long expire, and only the analysis is kept', async ({ page }) => {
  const email = await signIn(page);
  await toPrice(page, JD);
  await startButton(page).click();
  await expect(page.getByLabel(/Kubernetes/)).toBeVisible({ timeout: 45_000 });
  const done = await page.request.post(`/api/__test__/expire?email=${encodeURIComponent(email)}`);
  expect(await done.json()).toEqual({ expired: 1 });
  await page.reload();
  await expect(page.getByRole('heading', { name: 'This CV expired' })).toBeVisible({ timeout: 45_000 });
  await expect(page.getByText('6 credits returned.').first()).toBeVisible();
  expect(await balance(page)).toBe(98);
});

test('a sign-in that runs out mid-run asks again and carries on', async ({ page }) => {
  await signIn(page);
  await toPrice(page, JD);
  await startButton(page).click();
  await expect(page.getByLabel(/Kubernetes/)).toBeVisible({ timeout: 45_000 });

  // The token is refused and cannot be renewed.
  await page.route('**/api/**', (route) => route.fulfill({ status: 401, json: { code: 'AUTH_INVALID' } }));
  await page.route(/grant_type=refresh_token/, (route) => route.fulfill({ status: 400, json: { error_code: 'refresh_token_not_found', msg: 'Invalid Refresh Token' } }));
  await page.getByRole('button', { name: 'Skip all' }).click();
  const again = page.getByRole('dialog');
  await expect(again.getByLabel('Password')).toBeVisible({ timeout: 45_000 });
  await page.unroute('**/api/**');
  await page.unroute(/grant_type=refresh_token/);
  await again.getByLabel('Password').fill(PASSWORD);
  await again.getByRole('button', { name: 'Sign in' }).click();
  await expect(again).toBeHidden();
  await page.getByRole('button', { name: 'Skip all' }).click();
  await expect(page.getByRole('tab', { name: 'Preview' })).toBeVisible({ timeout: 45_000 });
});

test('a dearer template is charged once and going back is free', async ({ page }) => {
  await signIn(page);
  await toPrice(page, JD);
  await startButton(page).click();
  await page.getByRole('button', { name: 'Skip all' }).click({ timeout: 45_000 });
  await expect(page.getByRole('tab', { name: 'Preview' })).toBeVisible({ timeout: 45_000 });
  const where = new URL(page.url()).pathname;
  const before = await balance(page);

  const use = async (name: RegExp) => {
    await go(page, where, /./);
    await page.getByRole('button', { name: 'Change template' }).click();
    await page.getByRole('dialog', { name: 'Change template' }).getByRole('radio', { name }).click({ force: true });
    await page.getByRole('button', { name: 'Use this template' }).click();
    const confirm = page.getByRole('dialog').filter({ hasText: /^Use .+\?/ });
    const words = await confirm.innerText();
    await confirm.getByRole('button', { name: /Use this template/ }).click();
    await expect(confirm).toBeHidden({ timeout: 45_000 });
    return Number(words.match(/adds (\d+) credits/)?.[1] ?? 0);
  };

  const cost = await use(/Elegant/);
  expect(cost).toBeGreaterThan(0);
  expect(await balance(page)).toBe(before - cost);
  expect(await use(/Classic/)).toBe(0);
  expect(await use(/Elegant/)).toBe(0);
  expect(await balance(page)).toBe(before - cost);
});
