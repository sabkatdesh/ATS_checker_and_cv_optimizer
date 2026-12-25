import { execFileSync } from 'node:child_process';
import { expect, test } from '@playwright/test';
import { downloadButton, finishCv, go, JD, signIn, startButton, toPrice } from './helpers';

/** The words in a PDF, read the way the backend tests read them. */
const pdfText = (path: string) =>
  execFileSync('uv', ['run', 'python', '-c', 'import sys,pypdf; print(" ".join(p.extract_text() for p in pypdf.PdfReader(sys.argv[1]).pages).encode("ascii","ignore").decode())', path], { cwd: '..', encoding: 'utf-8' }).replace(/\s+/g, ' ');

test('from a job post to a reviewed, downloaded CV', async ({ page }) => {
  await signIn(page);
  await toPrice(page, JD);
  await startButton(page).click();
  await page.getByLabel(/Kubernetes/).fill('Two years of running services on Kubernetes');
  await page.getByRole('button', { name: 'Send answers' }).click();
  await expect(page.getByRole('tab', { name: 'Preview' })).toBeVisible({ timeout: 45_000 });
  await expect(page.getByAltText(/CV preview page 1/)).toBeVisible();

  await page.getByRole('tab', { name: /Changes/ }).click();
  await page.getByRole('button', { name: 'Edit' }).first().click();
  await page.getByLabel('Your wording').fill('Engineer who keeps payment pipelines running.');
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page.getByText('All changes saved')).toBeVisible();

  await page.getByRole('tab', { name: 'Preview' }).click();
  const [file] = await Promise.all([page.waitForEvent('download'), downloadButton(page).click()]);
  expect(file.suggestedFilename()).toMatch(/^CV-.*\.pdf$/);
  expect(await file.failure()).toBeNull();
  expect(pdfText(await file.path())).toContain('keeps payment pipelines running');

  await page.reload();
  await page.getByRole('tab', { name: /Changes/ }).click();
  await expect(page.getByText('keeps payment pipelines running', { exact: false })).toBeVisible();
});

test('a flagged claim locks the download until it is decided', async ({ page }) => {
  await finishCv(page, 'unsupported');
  await expect(page.getByRole('button', { name: 'Check 1 item first' })).toBeVisible();
  await page.getByRole('button', { name: 'Keep, it’s true' }).click();
  const [file] = await Promise.all([page.waitForEvent('download'), downloadButton(page).click()]);
  expect(pdfText(await file.path())).toContain('87%');
});

test('a letter is ordered later, edited and downloaded', async ({ page }) => {
  await finishCv(page);
  await page.getByRole('tab', { name: 'Letter' }).click();
  await page.getByRole('button', { name: 'Write the letter' }).click();
  const box = page.getByRole('textbox', { name: 'Cover letter' });
  await expect(box).toBeVisible({ timeout: 45_000 });
  await box.fill('Dear team,\n\nI keep payment pipelines running.\n\nRegards');
  await page.getByRole('button', { name: 'Save letter' }).click();
  await expect(page.getByText('Saved. PDF updated.')).toBeVisible();
  const [file] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Download letter' }).click()]);
  expect(pdfText(await file.path())).toContain('keep payment pipelines running');
});

test('another account cannot open the CV', async ({ page, browser }) => {
  await finishCv(page);
  const where = new URL(page.url()).pathname;
  const other = await browser.newPage();
  await signIn(other, 'other');
  await other.goto(where);
  await expect(other.getByText(/We can.t find this CV/)).toBeVisible();
  await other.close();
  await go(page, '/history', 'History');
});
