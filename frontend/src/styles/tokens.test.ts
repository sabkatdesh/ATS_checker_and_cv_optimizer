import { readFileSync } from 'node:fs';

const css = readFileSync('src/styles/tokens.css', 'utf8');
const tokens = new Map(
  [...css.matchAll(/--([\w-]+):\s*light-dark\(\s*(#[0-9a-f]{6}),\s*(#[0-9a-f]{6})\s*\)/gi)].map(
    (m) => [m[1]!, { light: m[2]!, dark: m[3]! }],
  ),
);

const channel = (hex: string, at: number) => {
  const c = parseInt(hex.slice(at, at + 2), 16) / 255;
  return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
};
const luminance = (hex: string) =>
  0.2126 * channel(hex, 1) + 0.7152 * channel(hex, 3) + 0.0722 * channel(hex, 5);
const ratio = (a: string, b: string) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
};

const SURFACES = ['bg', 'surface-1', 'surface-2', 'surface-3'];
const TEXT = ['text', 'text-muted', 'success', 'warning', 'danger', 'info'];
const UI = ['border', 'focus-ring'];
const NAMED = [
  ...SURFACES, ...TEXT, ...UI, 'accent', 'accent-contrast', 'field', 'on-field', 'sun',
  'diff-add', 'diff-remove', 'highlight-ai', 'hairline',
];

it('declares every token named in the design system, for both themes', () => {
  expect(NAMED.filter((name) => !tokens.has(name))).toEqual([]);
});

describe.each(['light', 'dark'] as const)('%s theme', (theme) => {
  const value = (name: string) => tokens.get(name)![theme];
  const failing = (pairs: [string, string][], min: number) =>
    pairs.filter(([a, b]) => ratio(value(a), value(b)) < min).map(([a, b]) => `${a} on ${b}`);

  it('keeps text pairs at 4.5:1', () => {
    const pairs: [string, string][] = TEXT.flatMap((t) => SURFACES.map((s) => [t, s] as [string, string]));
    pairs.push(['accent-contrast', 'accent'], ['on-field', 'field']);
    for (const mark of ['diff-add', 'diff-remove', 'highlight-ai']) pairs.push(['text', mark]);
    expect(failing(pairs, 4.5)).toEqual([]);
  });

  it('keeps field borders and the focus ring at 3:1', () => {
    expect(failing(UI.flatMap((u) => SURFACES.map((s) => [u, s] as [string, string])), 3)).toEqual([]);
  });
});
