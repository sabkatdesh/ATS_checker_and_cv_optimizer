import { wordDiff } from './wordDiff';

const join = (parts: ReturnType<typeof wordDiff>, type: string) => parts.filter((p) => p.type !== type).map((p) => p.text).join('');

it('marks only the words that changed', () => {
  const parts = wordDiff('Handled SME customers', 'Managed a portfolio of SME customers');
  expect(parts.filter((p) => p.type === 'remove').map((p) => p.text).join('')).toBe('Handled');
  expect(join(parts, 'remove')).toBe('Managed a portfolio of SME customers');
  expect(join(parts, 'add')).toBe('Handled SME customers');
});

it('never splits a Bangla word or conjunct', () => {
  const parts = wordDiff('পেমেন্ট সার্ভিস তৈরি করেছি', 'পেমেন্ট সার্ভিস তৈরি ও পরিচালনা করেছি using Go');
  const added = parts.filter((p) => p.type === 'add').map((p) => p.text).join('');
  expect(added).toContain('পরিচালনা');
  expect(added).toContain('using Go');
  expect(parts.every((p) => !/^[া-্]/.test(p.text))).toBe(true);
  expect(join(parts, 'add')).toBe('পেমেন্ট সার্ভিস তৈরি করেছি');
});
