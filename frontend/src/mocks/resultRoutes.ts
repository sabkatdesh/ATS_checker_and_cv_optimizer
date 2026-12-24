// The mock's result, review and download routes, built from a finished run.
import * as r from '../api/resultContract.ts';
import type { Run } from './runs.ts';

interface Ctx {
  problem: (status: number, code: string, extras?: Record<string, unknown>) => Response;
  reply: (schema: { parse: (v: unknown) => unknown }, body: unknown, status?: number) => Response;
}
type Decision = { decision: string; text?: string | null };
export interface Review {
  rev: number;
  lines: Record<string, Decision>;
  claims: Record<string, string>;
}

const line = (id: string, section: string, label: string, state: string, before: string | null, after: string | null, reason: string | null = null) =>
  ({ id, section, entry: label, label, field: 'responsibilities', before, after, state, reason, editable: true });

const LINES = [
  line('l-summary', 'professional_summary', '', 'changed', 'Banker.', 'Relationship manager with five years in SME banking.', 'the post asks for SME experience'),
  line('l-changed', 'work_experience', 'Relationship Manager, Example Bank', 'changed', 'Handled SME customers', 'Managed a portfolio of SME customers', 'the post asks for portfolio work'),
  line('l-added', 'work_experience', 'Relationship Manager, Example Bank', 'added', null, 'Cut processing costs by 40%'),
  line('l-removed', 'work_experience', 'Relationship Manager, Example Bank', 'removed', 'Seeking a challenging position', null),
  line('l-same', 'work_experience', 'Relationship Manager, Example Bank', 'unchanged', 'Completed KYC checks', 'Completed KYC checks'),
];

const textOf = (l: (typeof LINES)[number], d?: Decision) =>
  d?.decision === 'edited' ? (d.text ?? null) : d?.decision === 'rejected' ? l.before : d?.decision === 'removed' ? null : l.after;

export function resultOf(run: Run, scenario: string) {
  const review = (run.review ??= { rev: 0, lines: {}, claims: {} });
  const lines = LINES.map((l) => ({ ...l, decision: review.lines[l.id]?.decision ?? 'accepted', text: textOf(l, review.lines[l.id]) }));
  const claim = scenario === 'unsupported' ? (() => {
    const choice = review.claims.c1;
    const edited = review.lines['l-added'];
    const state = choice ?? (edited?.decision === 'edited' ? 'from_you' : edited ? 'resolved' : 'open');
    return [{ id: 'c1', kind: 'number', reason: 'We found no number like this in what you told us.', text: 'Cut processing costs by 40%', section: 'work_experience', severity: 'hard', line_id: 'l-added', state }];
  })() : [];
  const open = claim.filter((c) => c.state === 'open').length;
  const applies = scenario !== 'nurse';
  const decisions = Object.values(review.lines);
  const sections = ['professional_summary', 'work_experience'].map((key) => ({
    key,
    entries: [{ label: lines.find((l) => l.section === key)!.label, lines: lines.filter((l) => l.section === key) }],
  }));
  return {
    session_id: run.id, rev: review.rev, title: 'Senior Relationship Manager', company: 'Padma Bank',
    template_id: run.templateId, paid_tier: run.paidTier, accent: null, locale: 'en', profile_as_of: run.createdAt,
    score: { applies, before: applies ? 58 : null, after: applies ? 81 : null, current: applies ? 81 : null, breakdown: {}, missing: applies ? ['credit appraisal'] : [] },
    sections,
    counts: { changed: 2, added: 1, removed: 1, rejected: decisions.filter((d) => d.decision === 'rejected').length, edited: decisions.filter((d) => d.decision === 'edited').length },
    trust: { status: claim.length ? 'flagged' : 'ok', open_hard: open, claims: claim, checked: { cv: 1, answers: 0 }, unusual_instructions: false },
    warnings: scenario === 'fallback' ? ['CLASSIC_FALLBACK'] : [],
    can_download: open === 0,
    letter: run.letter ? { text: run.letter, has_pdf: true } : null,
  };
}

export async function resultRoute({ problem, reply }: Ctx, run: Run, action: string, scenario: string, request: Request) {
  if (run.status !== 'complete') return problem(409, 'SESSION_NOT_FINISHED');
  if (action === 'result') return reply(r.result, resultOf(run, scenario));
  if (action === 'download') {
    const open = resultOf(run, scenario).trust.open_hard;
    if (open) return problem(409, 'CLAIMS_UNRESOLVED', { open });
    const letter = new URL(request.url).searchParams.get('kind') === 'cover_letter';
    return reply(r.download, { url: 'https://files.example.test/file.pdf', filename: `${letter ? 'Letter' : 'CV'}-Padma-Bank.pdf`, expires_in: 300 });
  }
  const body = (await request.json()) as { rev: number; lines?: Record<string, Decision | null>; claims?: Record<string, string | null> };
  const review = (run.review ??= { rev: 0, lines: {}, claims: {} });
  if (body.rev !== review.rev) return problem(409, 'REVIEW_CONFLICT', { rev: review.rev });
  for (const [id, d] of Object.entries(body.lines ?? {})) {
    if (d) review.lines[id] = d;
    else delete review.lines[id];
  }
  for (const [id, choice] of Object.entries(body.claims ?? {})) {
    if (choice) review.claims[id] = choice;
    else delete review.claims[id];
    if (choice === 'removed') review.lines['l-added'] = { decision: 'rejected' };
  }
  review.rev += 1;
  return reply(r.result, resultOf(run, scenario));
}
