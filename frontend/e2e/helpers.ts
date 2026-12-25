import AxeBuilder from '@axe-core/playwright';
import { expect, type Page } from '@playwright/test';

export const PASSWORD = 'test-password-1';
export const JD = 'Senior Relationship Manager for SME and retail banking. Manage a loan portfolio, complete KYC and prepare credit files.';

/** The mock picks its behaviour from the part before "@"; "+tag" keeps parallel tests apart. */
export async function signIn(page: Page, scenario = 'happy') {
  const email = `${scenario}+${Math.random().toString(36).slice(2, 8)}@example.test`;
  await page.goto('/auth/sign-in');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { level: 1, name: 'Home' })).toBeVisible();
  return email;
}

/** Navigates inside the app, so the signed-in state is kept without a reload. */
export async function go(page: Page, path: string, heading: string | RegExp) {
  await page.goto(path);
  await expect(page.getByRole('heading', { level: 1, name: heading })).toBeVisible();
}

/** Walks the four steps of the wizard and stops with the price on screen. */
export async function toPrice(page: Page, jd = JD) {
  await go(page, '/new', 'New CV');
  await page.getByLabel('Job post').fill(jd);
  for (const step of ['Your CV', 'Look', 'Price']) {
    await page.getByRole('button', { name: 'Next' }).click();
    await expect(page.getByRole('heading', { level: 2, name: step })).toBeVisible();
  }
}

export const startButton = (page: Page) => page.getByRole('button', { name: /^Make my CV.*credits/ });

export async function startCv(page: Page, jd = JD) {
  await toPrice(page, jd);
  await startButton(page).click();
}

export async function expectNoSeriousViolations(page: Page, where: string) {
  const result = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
  const bad = result.violations
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => `${v.id}: ${v.nodes.slice(0, 3).map((n) => n.target.join(' ')).join(' | ')}`);
  expect(bad, where).toEqual([]);
}

export const sidewaysScroll = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
