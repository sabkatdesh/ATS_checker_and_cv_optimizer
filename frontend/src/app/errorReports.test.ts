import { scrub } from './errorReports';

it('keeps the kind of error and the page, never the words or the address', () => {
  const report = scrub({
    message: 'Cannot read Asha Rahman',
    exception: { values: [{ type: 'TypeError', value: 'asha@example.com', stacktrace: { frames: [{ filename: 'https://app.test/assets/a.js', lineno: 3, vars: { name: 'Asha' } }] } }] },
    request: { url: 'https://app.test/sessions/0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a01?x=1', headers: { a: 'b' } },
    breadcrumbs: [{ message: 'typed Asha' }],
    user: { email: 'asha@example.com' },
    extra: { cv: 'Asha' },
    release: 'abc123',
  });
  const sent = JSON.stringify(report);
  expect(sent).not.toMatch(/asha|0190a1b2|x=1/i);
  expect(report.exception?.values?.[0]?.type).toBe('TypeError');
  expect(report.tags).toEqual({ route: '/sessions/:id' });
  expect(report.release).toBe('abc123');
  expect(report.exception?.values?.[0]?.stacktrace?.frames?.[0]).toEqual({ filename: 'https://app.test/assets/a.js', lineno: 3 });
});
