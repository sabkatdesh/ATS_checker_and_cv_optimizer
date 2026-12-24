// Runs that already exist, and how the mock pages through them.
import type { Run } from './runs.ts';

const base = (id: string): Run => ({
  id, jobId: `${id}-job`, jd: 'A job post for a bank role.', price: 8, templateId: 'classic', paidTier: 'standard',
  coverLetter: false, letter: null, status: 'complete', createdAt: new Date().toISOString(),
  asks: false, hold: false, fails: false, slow: 1,
});

export const pastRuns = (): Run[] =>
  Array.from({ length: 25 }, (_, i) => ({
    ...base(`past-${i + 1}`),
    title: `Role ${i + 1}`,
    company: 'Padma Bank',
    thumbnail: '/templates/classic/thumbnail.webp',
    openClaims: i === 24 ? 1 : 0,
  }));

export const waitingRun = (): Run => ({ ...base('waiting-1'), status: 'awaiting_hitl', asks: true });

export function historyPage<T>(all: T[], url: URL) {
  const limit = Number(url.searchParams.get('limit') ?? 50);
  const from = Number(url.searchParams.get('cursor') ?? 0);
  return { sessions: all.slice(from, from + limit), next_cursor: from + limit < all.length ? String(from + limit) : null };
}
