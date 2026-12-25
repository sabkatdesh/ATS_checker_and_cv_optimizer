import { expect, test } from '@playwright/test';
import { go, PASSWORD, signIn, startCv, toPrice } from './helpers';

test('sign in, make a CV, find it in history, sign out', async ({ page }) => {
  await signIn(page);
  await startCv(page);
  await expect(page.getByRole('button', { name: 'Download CV' })).toBeVisible({ timeout: 30_000 });
  await go(page, '/history', 'History');
  await page.getByRole('button', { name: /Senior Relationship Manager/ }).click();
  await expect(page.getByRole('button', { name: 'Download CV' })).toBeVisible();
  await go(page, '/settings', 'Settings');
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByRole('heading', { level: 1, name: /right words/ })).toBeVisible();
});

test('stopping a run asks first and shows what came back', async ({ page }) => {
  await signIn(page, 'stop');
  await startCv(page);
  await expect(page.getByLabel(/loan portfolio/)).toBeVisible({ timeout: 20_000 });
  await page.getByRole('button', { name: 'Stop', exact: true }).click();
  await page.getByRole('dialog').getByRole('button', { name: /Stop and get \d+ back/ }).click();
  await expect(page.getByText(/credits returned/).first()).toBeVisible({ timeout: 20_000 });
});

test('too few credits is said in numbers', async ({ page }) => {
  await signIn(page, 'insufficient');
  await toPrice(page);
  await expect(page.getByText('You need 5 more credits')).toBeVisible();
  await expect(page.getByRole('button', { name: /^Make my CV/ })).toBeDisabled();
});

test('a reset request gets the same answer for any address', async ({ page }) => {
  await page.goto('/auth/reset');
  await page.getByLabel('Email').fill('nobody@example.test');
  await page.getByRole('button', { name: 'Send the link' }).click();
  await expect(page.getByText('If an account exists')).toBeVisible();
});

test('a recovery link leads to a new password', async ({ page }) => {
  const email = await signIn(page);
  const tokens = await (await page.request.post('http://localhost:4190/auth/v1/token?grant_type=password', { data: { email, password: PASSWORD } })).json();
  await page.evaluate(() => localStorage.clear());
  await page.goto('about:blank');
  await page.goto(`/auth/callback#access_token=${tokens.access_token}&refresh_token=${tokens.refresh_token}&expires_in=3600&token_type=bearer&type=recovery`);
  await expect(page.getByRole('heading', { name: 'Choose a new password' })).toBeVisible();
  await page.getByLabel('New password').fill('another-test-password');
  await page.getByRole('button', { name: 'Save password' }).click();
  await expect(page.getByText('Password changed.')).toBeVisible();
});

test('a hidden page looks like any wrong address', async ({ page }) => {
  await signIn(page);
  await go(page, '/jobs', 'Page not found');
});
