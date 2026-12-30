import { expect, test } from '@playwright/test';

// Mistakes that exist only in production: a blocked script, a refused origin, a missing header.
for (const path of ['/', '/auth/sign-in', '/auth/sign-up', '/legal/privacy', '/sessions/x']) {
  test(`${path} loads with the policy and no error`, async ({ page }) => {
    const errors: string[] = [];
    page.on('console', (message) => message.type() === 'error' && errors.push(message.text().slice(0, 120)));
    page.on('pageerror', (error) => errors.push(error.name));
    const response = await page.goto(path);
    expect(response?.status()).toBe(200);
    expect(response?.headers()['content-security-policy']).toContain("default-src 'self'");
    await page.waitForLoadState('networkidle');
    await expect(page.locator('#root')).not.toBeEmpty();
    expect(errors).toEqual([]);
  });
}

test('the legal pages say whether they were reviewed', async ({ page }) => {
  await page.goto('/legal/privacy');
  const draft = await page.getByText(/not legally reviewed/i).count();
  test.info().annotations.push({ type: 'legal', description: draft ? 'still marked as a draft' : 'reviewed' });
});
