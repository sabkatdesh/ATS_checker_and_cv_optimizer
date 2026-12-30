import { findLeaks } from '../scripts/scan-bundle.mjs';

it('passes ordinary built files', () => {
  expect(findLeaks([{ name: 'assets/a.js', text: 'const u="https://api.example.test"' }])).toEqual([]);
});

it.each([
  ['a.js', 'k="sb_secret_' + 'abcdefgh12345678"', 'a Supabase secret key'],
  ['a.js', '"postgresql://user:pw@host/db"', 'a database address'],
  ['a.js', '"AKIA' + 'ABCDEFGHIJKLMNOP"', 'an AWS key'],
  ['a.js', 'fetch("http://localhost:8010/x")', 'an address of this computer'],
  ['a.js.map', '{}', 'a source map'],
  ['404.html', '<p>', 'a 404 page, which would break the sign-in callback'],
])('fails on %s containing %s', (name, text, reason) => {
  expect(findLeaks([{ name, text }])).toEqual([`${name}: ${reason}`]);
});

it('allows the default address inside the sign-in library', () => {
  expect(findLeaks([{ name: 'a.js', text: 'url:"http://localhost:9999"' }])).toEqual([]);
});
