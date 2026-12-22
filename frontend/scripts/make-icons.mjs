// Draws the app icons from the mark. Run after the mark changes: node scripts/make-icons.mjs
import { readFile } from 'node:fs/promises';
import { chromium } from '@playwright/test';

const svg = await readFile(new URL('../public/favicon.svg', import.meta.url), 'utf8');
const mark = svg.replace(/<style>.*<\/style>/s, '');
const browser = await chromium.launch({ channel: process.env.CI ? undefined : 'msedge' });
const page = await browser.newPage();
// A maskable icon keeps the mark inside the middle 80%, where no launcher crops.
for (const [name, size, share] of [['icon-192', 192, 0.7], ['icon-512', 512, 0.7], ['maskable-512', 512, 0.56]]) {
  await page.setViewportSize({ width: size, height: size });
  const inner = Math.round(size * share);
  await page.setContent(
    `<body style="margin:0;width:${size}px;height:${size}px;display:grid;place-items:center;background:#ffd05c">${mark.replace('<svg', `<svg width="${inner}" height="${inner}"`)}</body>`,
  );
  await page.screenshot({ path: new URL(`../public/icons/${name}.png`, import.meta.url).pathname.replace(/^\/([A-Z]:)/i, '$1') });
}
await browser.close();
