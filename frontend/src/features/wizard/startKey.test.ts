import { startKey } from './startKey';

const body = { job_description: 'A post', cover_letter: false, quoted_price: 8 };

it('gives two tabs with the same form the same key', async () => {
  const one = await startKey('u', body, 's1');
  expect(one).toMatch(/^[0-9a-f]{64}$/);
  expect(await startKey('u', { quoted_price: 8, cover_letter: false, job_description: 'A post' }, 's1')).toBe(one);
});

it('gives a new key after a run exists, for another person or another form', async () => {
  const one = await startKey('u', body, null);
  expect(await startKey('u', body, 's2')).not.toBe(one);
  expect(await startKey('v', body, null)).not.toBe(one);
  expect(await startKey('u', { ...body, cover_letter: true }, null)).not.toBe(one);
});
