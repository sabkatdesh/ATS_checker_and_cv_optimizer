// Fails the build when what a first visit downloads grows past the budget.
import { readFile } from 'node:fs/promises';
import { gzipSync } from 'node:zlib';

const LIMIT_KB = 200;
const dist = new URL('../dist/', import.meta.url);
const manifest = JSON.parse(await readFile(new URL('.vite/manifest.json', dist), 'utf8'));
const entry = Object.keys(manifest).find((key) => manifest[key].isEntry);

const VISITS = {
  'signed out': ['src/features/landing/LandingPage.tsx'],
  'signed in': ['src/components/shell/AppShell.tsx', 'src/features/home/HomePage.tsx'],
};

let failed = false;
for (const [visit, lazy] of Object.entries(VISITS)) {
  const files = new Set();
  const add = (key) => {
    const chunk = manifest[key];
    if (!chunk) throw new Error(`Not in the build manifest: ${key}`);
    if (files.has(chunk.file)) return;
    files.add(chunk.file);
    (chunk.imports ?? []).forEach(add);
  };
  [entry, ...lazy].forEach(add);
  let bytes = 0;
  for (const file of files) bytes += gzipSync(await readFile(new URL(file, dist))).length;
  const kb = bytes / 1000;
  process.stdout.write(`${visit}: ${kb.toFixed(1)} KB of JavaScript, gzipped (limit ${LIMIT_KB})\n`);
  failed ||= kb > LIMIT_KB;
}
process.exit(failed ? 1 : 0);
