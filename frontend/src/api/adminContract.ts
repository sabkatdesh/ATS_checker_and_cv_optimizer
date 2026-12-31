import * as z from 'zod';

export const adminCosts = z.object({
  total_usd: z.string(),
  per_cv_usd: z.string().nullable(),
  monthly_budget_usd: z.string().nullable(),
  daily_budget_usd: z.string(),
  calls: z.number(),
  fallback_calls: z.number(),
  days: z.array(z.object({ day: z.string(), calls: z.number(), cost_usd: z.string() })),
  steps: z.array(z.object({ step: z.string(), calls: z.number(), cost_usd: z.string() })),
  generation: z.object({ allowed: z.boolean(), reason: z.string() }),
});
export const adminGeneration = z.object({ enabled: z.boolean() });
export const adminBonuses = z.object({
  held: z.array(z.object({ user_id: z.string(), display_name: z.string().nullable(), bonus_review_at: z.string().nullable() })),
});
export const adminApproved = z.object({ approved: z.number() });
