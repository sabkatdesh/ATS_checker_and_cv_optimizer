import { expect, test } from '@playwright/test';
import { expectNoSeriousViolations, go, signIn, startCv } from './helpers';

const PUBLIC: [string, RegExp | string][] = [
  ['/', /right words/],
  ['/auth/sign-in', 'Sign in'],
  ['/auth/sign-up', 'Create your account'],
  ['/auth/reset', 'Reset your password'],
  ['/auth/verify', 'Check your email'],
];
const SIGNED_IN: [string, string][] = [
  ['/new', 'New CV'], ['/history', 'History'], ['/profile', 'Profile'], ['/credits', 'Credits'],
  ['/settings', 'Settings'], ['/cover-letters', 'Cover letters'], ['/nope', 'Page not found'],
];

for (const scheme of ['light', 'dark'] as const) {
  test.describe(scheme, () => {
    test.use({ colorScheme: scheme });

    test('public pages pass the automated accessibility check', async ({ page }) => {
      for (const [path, heading] of PUBLIC) {
        await go(page, path, heading);
        await expectNoSeriousViolations(page, `${scheme} ${path}`);
      }
    });

    test('signed-in pages pass the automated accessibility check', async ({ page }) => {
      await signIn(page);
      await expectNoSeriousViolations(page, `${scheme} home`);
      for (const [path, heading] of SIGNED_IN) {
        await go(page, path, heading);
        await expectNoSeriousViolations(page, `${scheme} ${path}`);
      }
    });

    test('a run, its questions and the result pass the check', async ({ page }) => {
      await signIn(page, 'questions');
      await startCv(page);
      await expect(page.getByRole('progressbar')).toBeVisible();
      await expectNoSeriousViolations(page, `${scheme} running`);
      await page.getByLabel(/loan portfolio/).fill('About 20 crore', { timeout: 20_000 });
      await expectNoSeriousViolations(page, `${scheme} questions`);
      await page.getByRole('button', { name: 'Send answers' }).click();
      await expect(page.getByRole('button', { name: 'Download CV' })).toBeVisible({ timeout: 30_000 });
      await expectNoSeriousViolations(page, `${scheme} result`);
    });
  });
}
