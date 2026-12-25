import { expect, test, type Page } from '@playwright/test';
import { expectNoSeriousViolations, sidewaysScroll } from '../helpers';
import { go, JD, signIn, startButton, toPrice } from './helpers';

/** Every generation screen in turn, from the job post to the letter and history. */
async function tour(page: Page, scenario: string, jd: string, check: (where: string) => Promise<void>) {
  await signIn(page, scenario);
  await go(page, '/new', 'New CV');
  await check('job');
  await page.getByLabel('Job post').fill(jd);
  for (const step of ['Your CV', 'Look', 'Price']) {
    await page.getByRole('button', { name: 'Next' }).click();
    await expect(page.getByRole('heading', { level: 2, name: step })).toBeVisible();
    await page.waitForLoadState('networkidle');
    await check(step);
  }
  await startButton(page).click();
  await expect(page.getByRole('button', { name: 'Skip all' })).toBeVisible({ timeout: 45_000 });
  await check('questions');
  await page.getByRole('button', { name: 'Stop', exact: true }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await check('stop dialog');
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: 'Skip all' }).click();
  await expect(page.getByRole('tab', { name: 'Preview' })).toBeVisible({ timeout: 45_000 });
  await expect(page.getByAltText(/CV preview page 1/)).toBeVisible();
  await check('result');
  await page.getByRole('tab', { name: /Changes/ }).click();
  await check('changes');
  await page.getByRole('button', { name: 'Edit' }).first().click();
  await expect(page.getByLabel('Your wording')).toBeVisible();
  await check('line editor');
  await page.getByRole('tab', { name: 'Letter' }).click();
  await check('new letter');
  await page.getByRole('button', { name: 'Write the letter' }).click();
  await expect(page.getByRole('textbox', { name: 'Cover letter' })).toBeVisible({ timeout: 45_000 });
  await check('letter');
  for (const [path, heading] of [['/history', 'History'], ['/', /./], ['/profile', 'Profile']] as const) {
    await go(page, path, heading);
    await page.waitForLoadState('networkidle');
    await check(path);
  }
}

for (const scheme of ['light', 'dark'] as const) {
  test.describe(scheme, () => {
    test.use({ colorScheme: scheme });
    test('every generation screen passes the accessibility check', async ({ page }) => {
      test.setTimeout(180_000);
      await tour(page, 'unsupported', JD, (where) => expectNoSeriousViolations(page, `${scheme} ${where}`));
    });
  });
}

test('nothing scrolls sideways at 360 pixels with text at twice the size', async ({ page }, info) => {
  test.skip(info.project.name !== 'phone');
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 360, height: 780 });
  await page.addInitScript(() => {
    addEventListener('DOMContentLoaded', () => (document.documentElement.style.fontSize = '200%'));
  });
  const wide: string[] = [];
  await tour(page, 'long', `${JD} [e2e:long]`, async (where) => {
    // The check means nothing unless the large text and the long title are really on screen.
    expect(await page.evaluate(() => getComputedStyle(document.documentElement).fontSize), where).toBe('32px');
    if (where === 'result') await expect(page.getByText(/(Seniorplatformengineer){3}/).first()).toBeVisible();
    if (where === '/profile') await expect(page.getByLabel('Full name')).toHaveValue(/^Mohammad Abdullah Al Mamun/);
    const extra = await sidewaysScroll(page);
    if (extra > 0) wide.push(`${where}: ${extra}px`);
  });
  expect(wide).toEqual([]);
});

test('from the job post to the download by keyboard, with focus where it should be', async ({ page }) => {
  await signIn(page);
  await go(page, '/new', 'New CV');
  await page.getByLabel('Job post').focus();
  await page.keyboard.insertText(JD);
  const press = async (name: string | RegExp, role: 'button' | 'tab' = 'button') => {
    const target = page.getByRole(role, { name, exact: typeof name === 'string' });
    await expect(target).toBeEnabled({ timeout: 45_000 });
    for (let i = 0; i < 60 && !(await target.evaluate((el) => el === document.activeElement)); i++) await page.keyboard.press('Tab');
    await expect(target).toBeFocused();
    await page.keyboard.press('Enter');
  };
  for (const step of ['Your CV', 'Look', 'Price']) {
    await press('Next');
    await expect(page.getByRole('heading', { level: 2, name: step })).toBeFocused();
  }
  await press(/^Make my CV.*credits/);
  await expect(page.getByRole('button', { name: 'Skip all' })).toBeVisible({ timeout: 45_000 });
  await press('Stop');
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: 'Stop', exact: true })).toBeFocused();
  await press('Skip all');
  await expect(page.getByRole('tab', { name: 'Preview' })).toBeVisible({ timeout: 45_000 });
  const [file] = await Promise.all([page.waitForEvent('download'), press('Download CV')]);
  expect(await file.failure()).toBeNull();
});

test('the price bar never covers the field in use', async ({ page }, info) => {
  test.skip(info.project.name !== 'phone');
  await page.setViewportSize({ width: 360, height: 640 });
  await signIn(page);
  await toPrice(page, JD);
  const bar = page.locator('div.sticky').filter({ has: startButton(page) });
  const covered: string[] = [];
  for (let i = 0; i < 30; i++) {
    await page.keyboard.press('Tab');
    const top = (await bar.boundingBox())!.y;
    const field = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      if (!el?.closest('main') || el.closest('.sticky')) return null;
      return { bottom: el.getBoundingClientRect().bottom, name: el.textContent || el.getAttribute('type') || el.tagName };
    });
    if (field && field.bottom > top + 1) covered.push(field.name);
  }
  expect(covered).toEqual([]);
});
