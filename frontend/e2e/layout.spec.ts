import { expect, test } from '@playwright/test';
import { go, JD, sidewaysScroll, signIn, startCv } from './helpers';

test('nothing scrolls sideways on a narrow phone with long Bengali text', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto('/');
  expect(await sidewaysScroll(page), 'landing').toBeLessThanOrEqual(0);
  await signIn(page, 'bengali');
  for (const [path, heading] of [['/new', 'New CV'], ['/profile', 'Profile'], ['/history', 'History'], ['/credits', 'Credits'], ['/settings', 'Settings']] as const) {
    await go(page, path, heading);
    await page.waitForLoadState('networkidle');
    expect(await sidewaysScroll(page), path).toBeLessThanOrEqual(0);
  }
});

test('buttons, fields and navigation are at least 44px tall on a phone', async ({ page }, info) => {
  test.skip(info.project.name !== 'phone');
  await signIn(page);
  for (const [path, heading] of [['/new', 'New CV'], ['/profile', 'Profile'], ['/settings', 'Settings']] as const) {
    await go(page, path, heading);
    await page.waitForLoadState('networkidle');
    const small = await page.evaluate(() =>
      [...document.querySelectorAll<HTMLElement>('button, select, input:not([type=radio]):not([type=checkbox]), textarea, nav a, label:has(input[type=radio]), label:has(input[type=checkbox])')]
        .filter((el) => el.offsetParent !== null && el.getBoundingClientRect().height < 43.5)
        .map((el) => `${el.tagName} ${el.textContent?.trim().slice(0, 30)}`),
    );
    expect(small, path).toEqual([]);
  }
});

test('a CV can be started with the keyboard alone', async ({ page }) => {
  await signIn(page);
  await go(page, '/new', 'New CV');
  await page.getByLabel('Job post').focus();
  await page.keyboard.insertText(JD);
  const press = async (name: string | RegExp) => {
    const button = page.getByRole('button', { name });
    await expect(button).toBeEnabled();
    for (let i = 0; i < 40 && !(await button.evaluate((el) => el === document.activeElement)); i++) await page.keyboard.press('Tab');
    await expect(button).toBeFocused();
    expect(await button.evaluate((el) => getComputedStyle(el).outlineStyle)).not.toBe('none');
    await page.keyboard.press('Enter');
  };
  for (const heading of ['Your CV', 'Look', 'Price']) {
    await press('Next');
    await expect(page.getByRole('heading', { level: 2, name: heading })).toBeVisible();
  }
  await press(/^Make my CV.*credits/);
  await expect(page).toHaveURL(/\/sessions\//);
});

test('reduced motion leaves nothing animating', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await signIn(page);
  await startCv(page);
  await expect(page.getByRole('progressbar')).toBeVisible();
  const moving = await page.evaluate(() => document.getAnimations().filter((a) => Number(a.effect?.getComputedTiming().duration) > 20).length);
  expect(moving).toBe(0);
});

test('a chosen dark theme holds on a light phone, from the first paint', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'light' });
  await signIn(page);
  await go(page, '/settings', 'Settings');
  await page.getByLabel('Dark').check();
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
});

test('a page title takes focus after navigation without drawing a box', async ({ page }) => {
  await signIn(page);
  await go(page, '/history', 'History');
  const title = page.getByRole('heading', { level: 1 });
  await expect(title).toBeFocused();
  await expect(title).toHaveCSS('outline-style', 'none');
});
