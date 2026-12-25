import { expect, type Page } from '@playwright/test';
import { go, signIn, startButton, toPrice } from '../helpers';

export { go, signIn, startButton, toPrice } from '../helpers';

// The real API refuses a job post under 100 words.
export const JD =
  'About the role: we are hiring a senior Python engineer to join our team. Responsibilities include building backend services. Requirements: five years of experience, strong skills, remote friendly. Benefits and salary are competitive. Candidates should apply. '.repeat(
    3,
  );

export const downloadButton = (page: Page) => page.getByRole('button', { name: 'Download CV' });

/** Signs in, starts a CV and skips the model's question, leaving the finished result. */
export async function finishCv(page: Page, scenario = 'happy') {
  const email = await signIn(page, scenario);
  await toPrice(page, JD);
  await startButton(page).click();
  await page.getByRole('button', { name: 'Skip all' }).click({ timeout: 45_000 });
  await expect(page.getByRole('tab', { name: 'Preview' })).toBeVisible({ timeout: 45_000 });
  return email;
}

export const balance = async (page: Page) => {
  await go(page, '/credits', 'Credits');
  return Number((await page.getByTestId('balance').innerText()).replace(/\D/g, ''));
};

/** How many CVs the history page lists. */
export const runs = async (page: Page) => {
  await go(page, '/history', 'History');
  await expect(page.getByRole('main')).toContainText(/engineer|Role|CV|Job/i);
  return page.locator('main li').count();
};
