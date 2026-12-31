// The API as read from the backend (app/api/routers, app/domain/jobs/events.py).
import * as z from 'zod';

const text = z.string().nullish().transform((v) => v ?? '');
const list = <T extends z.ZodType>(item: T) => z.array(item).nullish().transform((v) => v ?? []);

export const sessionStatus = z.enum([
  'running', 'awaiting_hitl', 'awaiting_cover_letter_options', 'complete',
  'error', 'cancelled', 'expired', 'ineligible',
]);
export type SessionStatus = z.infer<typeof sessionStatus>;

export const experience = z.looseObject({
  job_title: text, company: text, start_date: text, end_date: text,
  responsibilities: z.union([z.array(z.string()), z.string()]).nullish(),
  achievements: z.union([z.array(z.string()), z.string()]).nullish(),
});

const entry = z.looseObject({});

export const profile = z.looseObject({
  full_name: text, email: text, phone: text, location: text, linkedin: text, github: text,
  portfolio: text, summary: text, domain: z.string().nullish(), preferred_template: z.string().nullish(),
  accent_color: z.string().nullish(), bangla_mode: z.boolean().nullish(),
  skills: z.looseObject({}).nullish(),
  experience: list(experience), education: list(entry), certifications: list(entry), projects: list(entry),
  licenses: list(entry), publications: list(entry), awards: list(entry),
});
export type Profile = z.infer<typeof profile>;

export const profileResponse = z.object({ profile: profile.nullable() });
export const message = z.looseObject({ message: z.string().optional() });
export const jobStarted = z.object({ job_id: z.string() });
export const importResult = z.looseObject({ status: z.string().optional(), profile: z.looseObject({}).optional() });

export const sessionStarted = z.object({
  thread_id: z.string(), job_id: z.string(), status: z.string(), price: z.number(), balance: z.number(),
});
export const resumed = z.looseObject({ status: z.string(), job_id: z.string().nullish() });

const sessionFields = {
  thread_id: z.string(),
  status: sessionStatus,
  job_description: text,
  ats_score: z.number().nullish(),
  eligibility_score: z.number().nullish(),
  pdf_url: z.string().nullish(),
  template_id: z.string().nullish(),
  domain: z.string().nullish(),
  cover_letter_requested: z.boolean().nullish(),
  cover_letter_text: z.string().nullish(),
  cover_letter_pdf_url: z.string().nullish(),
  created_at: z.string().nullish(),
  title: z.string().nullish(),
  company: z.string().nullish(),
  open_claims: z.number().nullish(),
  thumbnail_url: z.string().nullish(),
};
export const session = z.object(sessionFields);
export type Session = z.infer<typeof session>;
export const sessionList = z.object({ sessions: z.array(session), next_cursor: z.string().nullish() });

export const refund = z.object({ captured: z.number(), released: z.number() });
export const question = z.object({ id: z.string(), text: z.string(), hint: z.string().nullish() });
const letterJob = z.object({ id: z.string(), status: z.string(), refund: refund.nullish() });

export const sessionState = z.object({
  ...sessionFields,
  job_id: z.string().nullish(),
  paid_tier: z.string().nullish(),
  gaps: list(z.string()),
  cover_letter_tone: z.string().nullish(),
  cover_letter_length: z.string().nullish(),
  questions: list(question),
  expires_at: z.string().nullish(),
  refund: refund.nullish(),
  warnings: list(z.string()),
  letter_job: letterJob.nullish(),
  pipeline: z.looseObject({
    ats_before: z.unknown(), ats_after: z.unknown(), warnings: z.unknown(),
    error_code: z.string().nullish(),
  }).nullish(),
});
export type SessionState = z.infer<typeof sessionState>;

export const jobState = z.looseObject({
  id: z.string(), status: z.string(), stage: z.string().nullish(), pct: z.number().nullish(),
  events: z.array(z.object({ seq: z.number(), type: z.string(), data: z.looseObject({}) })).optional(),
  refund_now: refund.nullish(),
  error_code: z.string().nullish(),
  session_id: z.string().nullish(),
  kind: z.string().nullish(),
});

export const jobCancel = z.object({ job_id: z.string(), status: z.string(), refund: refund.nullish() });
export const sessionCancel = z.looseObject({ status: z.string(), credits_returned: z.number().nullish() });

export const tier = z.enum(['standard', 'designed', 'premium']);
export type Tier = z.infer<typeof tier>;
export const photoMode = z.enum(['none', 'optional', 'required']);

export const template = z.looseObject({
  id: z.string(), name: z.string(), name_bn: text, description: text,
  tier: z.string().nullish(), price: z.number().nullish(),
  ats_safe: z.boolean().nullish(), columns: z.number().nullish(), photo: z.boolean().nullish(),
  photo_mode: photoMode.nullish(), max_pages: z.number().nullish(),
  recommended_domains: list(z.string()),
  accent: z.object({ default: z.string(), palette: z.array(z.string()) }).nullish(),
  version: z.number().nullish(), thumbnail_url: z.string().nullish(),
});
export type Template = z.infer<typeof template>;
export const templateList = z.object({ templates: z.array(template) });

export const preview = z.object({
  render_id: z.string(), template_id: z.string(), page_count: z.number(),
  pages: z.array(z.string()), thumbnail_url: z.string(), pdf_url: z.string().nullable(),
  watermarked: z.boolean(), warnings: list(z.string()), cached: z.boolean(), render_ms: z.number(),
});
export type Preview = z.infer<typeof preview>;

export const switchResult = z.object({
  template_id: z.string(), paid_tier: z.string(), charged: z.number(), balance: z.number(),
});
export type SwitchResult = z.infer<typeof switchResult>;

export const photoInfo = z.object({ photo_id: z.string(), width: z.number(), height: z.number(), url: z.string() });
export type PhotoInfo = z.infer<typeof photoInfo>;

export const quote = z.object({
  price: z.number(),
  breakdown: z.object({ tier: z.number(), cover_letter: z.number(), deep_tailoring: z.number() }),
  tier: z.string(), available: z.number(), sufficient: z.boolean(), daily_remaining: z.number().nullish(),
});
export type Quote = z.infer<typeof quote>;

export const balance = z.looseObject({
  balance: z.number(), held: z.number(), total: z.number(), cost_per_cv: z.number(),
});
export const ledger = z.object({
  items: z.array(z.looseObject({
    id: z.union([z.string(), z.number()]).nullish(), amount: z.number(), type: z.string().nullish(),
    description: z.string(), created_at: z.string().nullish(), held_change: z.number().nullish(),
  })),
  next_cursor: z.string().nullish(),
});
export type LedgerItem = z.infer<typeof ledger>['items'][number];

export const bonus = z.object({ status: z.string(), balance: z.unknown() });

export const account = z.object({
  email: z.string().nullable(),
  terms_version: z.string(),
  terms_accepted: z.boolean(),
  delete_after: z.string().nullable(),
});
export const termsAccepted = z.object({ terms_accepted: z.boolean() });
export const deletion = z.object({ delete_after: z.string().nullable() });
export const exportLink = z.object({ url: z.string(), expires_in: z.number() });
