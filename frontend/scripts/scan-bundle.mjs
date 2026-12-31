// Fails when something that must never be published is in the built files.
import { readFile, readdir } from 'node:fs/promises';
import { join, relative } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const TEXT = [
  [/sb_secret_[A-Za-z0-9_-]{8}/, 'a Supabase secret key'],
  [/postgres(ql)?:\/\/[^\s"'`]+@/, 'a database address'],
  [/AKIA[0-9A-Z]{16}/, 'an AWS key'],
  // :9999 is the unused default inside the Supabase sign-in library.
  [/localhost:(?!9999)\d+/, 'an address of this computer'],
];
const NAMES = [
  [/\.map$/, 'a source map'],
  [/(^|\/)404\.html$/, 'a 404 page, which would break the sign-in callback'],
];

export function findLeaks(files) {
  return files.flatMap(({ name, text }) => [
    ...NAMES.filter(([pattern]) => pattern.test(name)).map(([, reason]) => `${name}: ${reason}`),
    ...TEXT.filter(([pattern]) => pattern.test(text)).map(([, reason]) => `${name}: ${reason}`),
  ]);
}

async function main() {
  const dist = fileURLToPath(new URL('../dist/', import.meta.url));
  const entries = await readdir(dist, { recursive: true, withFileTypes: true });
  const files = await Promise.all(
    entries
      .filter((e) => e.isFile())
      .map(async (e) => {
        const path = join(e.parentPath, e.name);
        const text = /\.(js|css|html|json|txt|map|webmanifest)$|_headers$/.test(e.name) ? await readFile(path, 'utf8') : '';
        return { name: relative(dist, path).replaceAll('\\', '/'), text };
      }),
  );
  const found = findLeaks(files);
  if (found.length) {
    console.error(found.join('\n'));
    process.exit(1);
  }
  console.log(`scanned ${files.length} built files: clean`);
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) await main();
