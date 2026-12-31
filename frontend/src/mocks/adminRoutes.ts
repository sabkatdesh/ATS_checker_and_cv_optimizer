// The owner page of the mock: only the "owner" scenario is an admin.
import * as a from '../api/adminContract.ts';

export interface MockAdmin {
  paused: boolean;
  held: string[];
}

export const newAdmin = (): MockAdmin => ({ paused: false, held: ['0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a01'] });

type Reply = (schema: { parse: (v: unknown) => unknown }, body: unknown) => Response;

export function adminRoute(path: string, method: string, body: { enabled?: boolean }, admin: MockAdmin, reply: Reply): Response | null {
  if (path === '/admin/costs') {
    return reply(a.adminCosts, {
      total_usd: '1.20', per_cv_usd: '0.15', monthly_budget_usd: '30', daily_budget_usd: '3', calls: 8, fallback_calls: 1,
      days: [{ day: '2026-12-31', calls: 8, cost_usd: '1.20' }],
      steps: [{ step: 'tailor', calls: 8, cost_usd: '1.20' }],
      generation: admin.paused ? { allowed: false, reason: 'switched_off' } : { allowed: true, reason: 'ok' },
    });
  }
  if (path === '/admin/generation' && method === 'POST') {
    admin.paused = !body.enabled;
    return reply(a.adminGeneration, { enabled: !admin.paused });
  }
  if (path === '/admin/bonuses') {
    return reply(a.adminBonuses, { held: admin.held.map((user_id) => ({ user_id, display_name: null, bonus_review_at: null })) });
  }
  if (path === '/admin/bonuses/approve') {
    const approved = admin.held.length;
    admin.held = [];
    return reply(a.adminApproved, { approved });
  }
  return null;
}
