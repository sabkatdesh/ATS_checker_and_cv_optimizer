import { expect, test } from '@playwright/test';
import { expectNoSeriousViolations, go, JD, sidewaysScroll, signIn, startButton } from './helpers';

test('picks a template, previews the CV and switches up a tier', async ({ page }) => {
  await signIn(page);
  await go(page, '/new', 'New CV');
  await page.getByLabel('Job post').fill(JD);
  await page.getByRole('button', { name: 'Next' }).click();
  await expect(page.getByRole('heading', { level: 2, name: 'Your CV' })).toBeVisible();
  await page.getByRole('button', { name: 'Next' }).click();
  await expect(page.getByRole('radio', { name: /Tech Sidebar/ })).toBeAttached();
  await expect(page.getByRole('radio', { name: /Classic|Elegant|Tech Sidebar/ }).first()).toBeAttached();
  await expectNoSeriousViolations(page, 'template gallery');
  expect(await sidewaysScroll(page)).toBeLessThanOrEqual(0);
  await page.getByRole('radio', { name: /Tech Sidebar/ }).check({ force: true });
  await page.getByRole('button', { name: 'Next' }).click();
  await startButton(page).click();
  await expect(page.getByRole('button', { name: 'Download CV' })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByAltText('CV preview page 1 of 2')).toBeVisible();
  await expectNoSeriousViolations(page, 'result preview');

  await page.getByRole('button', { name: 'Change template' }).click();
  await page.getByRole('dialog', { name: 'Change template' }).getByRole('radio', { name: /Elegant/ }).click({ force: true });
  await expect(page.getByText(/Preview only/)).toBeVisible();
  await page.getByRole('button', { name: 'Use this template' }).click();
  const confirm = page.getByRole('dialog', { name: 'Use Elegant?' });
  await expect(confirm).toContainText('adds 2 credits');
  await expectNoSeriousViolations(page, 'switch dialog');
  await confirm.getByRole('button', { name: /Use this template/ }).click();
  await expect(confirm).toBeHidden();
  expect(await sidewaysScroll(page)).toBeLessThanOrEqual(0);
});

test('the profile photo shows the size rule without sending the file', async ({ page }) => {
  await signIn(page);
  await go(page, '/profile', 'Profile');
  await expectNoSeriousViolations(page, 'profile with photo');
  await page.getByLabel('Choose a photo').setInputFiles({ name: 'big.jpg', mimeType: 'image/jpeg', buffer: Buffer.alloc(5 * 1024 * 1024 + 1) });
  await expect(page.getByText(/larger than 5 MB/)).toBeVisible();
});
