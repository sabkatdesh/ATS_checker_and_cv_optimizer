// The mock's preview, template-switch and photo routes (kept apart from server.ts for size).
import * as c from '../api/contract.ts';
import { TIER_PRICE, templates } from './fixtures.ts';
import type { Run } from './runs.ts';

const RANK: Record<string, number> = { standard: 0, designed: 1, premium: 2 };
// One grey pixel: enough for an <img> to load in tests and demos.
const PIXEL = Uint8Array.from(atob('UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA=='), (ch) => ch.charCodeAt(0));

export interface PhotoRecord { photo_id: string; width: number; height: number; url: string }
interface Ctx {
  json: (status: number, body: unknown, headers?: Record<string, string>) => Response;
  problem: (status: number, code: string, extras?: Record<string, unknown>) => Response;
  reply: (schema: { parse: (v: unknown) => unknown }, body: unknown, status?: number) => Response;
}
interface UserLike { balance: number; photo?: PhotoRecord | null; ledger: Record<string, unknown>[] }

const templateOf = (id: unknown) => templates.find((t) => t.id === id);

export function thumbnail(id: string): Response | null {
  if (!templateOf(id)) return null;
  return new Response(PIXEL, { status: 200, headers: { 'content-type': 'image/webp', 'cache-control': 'public, max-age=86400, immutable' } });
}

// A self-contained A4 page picture, so previews load with no network (CSP allows data: images).
function pageImage(name: string, page: number, marked: boolean): string {
  const mark = marked ? '<text x="620" y="900" font-size="150" fill="#111827" fill-opacity=".14" text-anchor="middle" transform="rotate(-32 620 900)">PREVIEW</text>' : '';
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="1240" height="1754" viewBox="0 0 1240 1754"><rect width="1240" height="1754" fill="#fff"/><rect x="120" y="120" width="560" height="56" fill="#1f3a5f"/><text x="120" y="260" font-size="44" font-family="sans-serif">${name} (page ${page})</text>${[0, 1, 2, 3, 4, 5, 6].map((i) => `<rect x="120" y="${340 + i * 90}" width="${900 - (i % 3) * 120}" height="22" fill="#cbd5e1"/>`).join('')}${mark}</svg>`;
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}

export function previewRoute(ctx: Ctx, run: Run, body: Record<string, unknown>, count = 2): Response {
  const template = templateOf(body.template_id);
  if (!template) return ctx.problem(422, 'TEMPLATE_UNKNOWN');
  if (run.status !== 'complete') return ctx.problem(409, 'RERENDER_UNAVAILABLE');
  const marked = (RANK[template.tier] ?? 0) > (RANK[run.paidTier] ?? 0);
  const pages = Array.from({ length: count }, (_, i) => pageImage(template.name, i + 1, marked));
  return ctx.reply(c.preview, {
    render_id: `render-${run.id}-${template.id}`, template_id: template.id, page_count: count, pages,
    thumbnail_url: `/templates/${template.id}/thumbnail.webp`, pdf_url: marked ? null : 'https://files.example.test/cv.pdf',
    watermarked: marked, warnings: count > 2 ? [`pages_over_target:${count}:2`] : [], cached: false, render_ms: 400,
  });
}

export function switchRoute(ctx: Ctx, user: UserLike, run: Run, body: Record<string, unknown>, newId: (k: string) => string): Response {
  const template = templateOf(body.template_id);
  if (!template) return ctx.problem(422, 'TEMPLATE_UNKNOWN');
  if (run.status !== 'complete') return ctx.problem(409, 'SESSION_NOT_FINISHED');
  const up = (RANK[template.tier] ?? 0) > (RANK[run.paidTier] ?? 0);
  const cost = up ? (TIER_PRICE[template.tier] ?? 0) - (TIER_PRICE[run.paidTier] ?? 0) : 0;
  if (cost > user.balance) {
    return ctx.problem(402, 'INSUFFICIENT_CREDITS', { credits_required: cost, credits_available: user.balance });
  }
  if (cost) {
    user.balance -= cost;
    user.ledger.unshift({ id: newId('tx'), amount: -cost, type: 'spend', description: 'Template upgrade', created_at: new Date().toISOString(), session_id: run.id });
    run.paidTier = template.tier;
  }
  run.templateId = template.id;
  return ctx.reply(c.switchResult, { template_id: template.id, paid_tier: run.paidTier, charged: cost, balance: user.balance });
}

export async function photoRoute(ctx: Ctx, user: UserLike, method: string, request: Request): Promise<Response> {
  if (method === 'GET') return user.photo ? ctx.reply(c.photoInfo, user.photo) : ctx.problem(404, 'PHOTO_NOT_FOUND');
  if (method === 'DELETE') {
    user.photo = null;
    return new Response(null, { status: 204 });
  }
  const form = await request.formData().catch(() => null);
  const file = form?.get('file');
  if (!(file instanceof File)) return ctx.problem(415, 'PHOTO_TYPE');
  if (file.size > 5 * 1024 * 1024) return ctx.problem(413, 'PHOTO_TOO_LARGE');
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) return ctx.problem(415, 'PHOTO_TYPE');
  user.photo = { photo_id: `photo-${Date.now()}`, width: 600, height: 600, url: 'data:image/svg+xml;utf8,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 width=%22600%22 height=%22600%22%3E%3Crect width=%22600%22 height=%22600%22 fill=%22%2394a3b8%22/%3E%3C/svg%3E' };
  return ctx.reply(c.photoInfo, user.photo, 201);
}
