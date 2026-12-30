// The result, review, download and job post routes (app/api/routers/results.py, jd.py).
import * as z from 'zod';

const decision = z.enum(['accepted', 'rejected', 'edited', 'removed']);
export type Decision = z.infer<typeof decision>;

export const line = z.object({
  id: z.string(),
  section: z.string(),
  entry: z.union([z.string(), z.number()]).nullish(),
  field: z.string(),
  before: z.string().nullish(),
  after: z.string().nullish(),
  state: z.enum(['unchanged', 'changed', 'added', 'removed']),
  reason: z.string().nullish(),
  decision: decision.nullish(),
  text: z.string().nullish(),
  label: z.string().nullish(),
  editable: z.boolean().nullish(),
});
export type Line = z.infer<typeof line>;

export const claim = z.object({
  id: z.string(),
  kind: z.string(),
  reason: z.string(),
  text: z.string(),
  section: z.string(),
  severity: z.enum(['hard', 'soft']),
  line_id: z.string().nullish(),
  state: z.enum(['open', 'kept', 'removed', 'resolved', 'from_you']),
});
export type Claim = z.infer<typeof claim>;

export const result = z.object({
  session_id: z.string(),
  rev: z.number(),
  title: z.string().nullish(),
  company: z.string().nullish(),
  template_id: z.string().nullish(),
  paid_tier: z.string().nullish(),
  accent: z.string().nullish(),
  locale: z.string().nullish(),
  profile_as_of: z.string().nullish(),
  score: z.object({
    applies: z.boolean(),
    before: z.number().nullish(),
    after: z.number().nullish(),
    current: z.number().nullish(),
    breakdown: z.unknown(),
    missing: z.array(z.string()),
  }),
  sections: z.array(z.object({ key: z.string(), entries: z.array(z.object({ label: z.string().nullish(), lines: z.array(line) })) })),
  counts: z.object({ changed: z.number(), added: z.number(), removed: z.number(), rejected: z.number(), edited: z.number() }),
  trust: z.object({
    status: z.string().nullish(),
    open_hard: z.number(),
    claims: z.array(claim),
    checked: z.unknown(),
    unusual_instructions: z.unknown(),
  }),
  warnings: z.array(z.string()),
  can_download: z.boolean(),
  letter: z.object({ text: z.string().nullish(), has_pdf: z.boolean() }).nullish(),
});
export type Result = z.infer<typeof result>;

export const download = z.object({ url: z.string(), filename: z.string(), expires_in: z.number() });
export const jdCheck = z.object({
  valid: z.boolean(),
  reason: z.string().nullish(),
  message: z.string().nullish(),
  chars: z.number(),
  unusual_instructions: z.unknown(),
});
export const jdFile = z.object({ text: z.string(), source: z.string(), chars: z.number() });
export const letterOrder = z.object({ job_id: z.string(), price: z.number(), balance: z.number() });
export const letterSaved = z.looseObject({ has_pdf: z.boolean().nullish(), page_count: z.number().nullish() });

export const letterCheck = z.object({
  claims: z.array(z.object({ id: z.string(), sentence: z.string(), kind: z.enum(['number', 'skill']), value: z.string() })),
});
