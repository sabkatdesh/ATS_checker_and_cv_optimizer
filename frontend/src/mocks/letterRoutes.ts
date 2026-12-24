// Ordering a letter for a finished run, and its job.
import * as r from '../api/resultContract.ts';
import type { Run } from './runs.ts';

export const LETTER_PRICE = 2;

interface Ctx {
  problem: (status: number, code: string, extras?: Record<string, unknown>) => Response;
  reply: (schema: { parse: (v: unknown) => unknown }, body: unknown, status?: number) => Response;
}
interface Payer {
  balance: number;
}

export function orderLetter({ problem, reply }: Ctx, user: Payer, run: Run, jobId: string, write: () => void) {
  if (run.letter) return problem(409, 'LETTER_EXISTS');
  if (run.letterJob?.status === 'running') return problem(409, 'LETTER_IN_PROGRESS');
  if (user.balance < LETTER_PRICE) return problem(402, 'INSUFFICIENT_CREDITS', { credits_required: LETTER_PRICE, credits_available: user.balance });
  user.balance -= LETTER_PRICE;
  run.letterJob = { id: jobId, status: 'running', refund: null };
  write();
  return reply(r.letterOrder, { job_id: jobId, price: LETTER_PRICE, balance: user.balance }, 202);
}
