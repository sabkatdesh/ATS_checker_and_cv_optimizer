// What the UI knows about a job, folded from its events (see app/domain/jobs/events.py).
import * as z from 'zod';
import type { JobEventRaw, StreamState } from './jobStream.ts';

export interface Refund {
  captured: number;
  released: number;
}

export interface Question {
  id: string;
  text: string;
  hint?: string | null;
}

export interface JobProgress {
  status: 'running' | 'awaiting_input' | 'cancelling' | 'cancelled' | 'succeeded' | 'failed';
  stage: string | null;
  pct: number;
  events: JobEventRaw[];
  questions: Question[] | null;
  refund: Refund | null;
  errorCode: string | null;
  warnings: string[];
  expiresAt: string | null;
}

const eventData = z.looseObject({
  stage: z.string().optional(),
  pct: z.number().optional(),
  questions: z.array(z.object({ id: z.string(), text: z.string(), hint: z.string().nullish() })).optional(),
  expires_at: z.string().nullish(),
  code: z.string().optional(),
  refund: z.object({ captured: z.number(), released: z.number() }).nullish(),
});

export const initialProgress: JobProgress = {
  status: 'running',
  stage: null,
  pct: 0,
  events: [],
  questions: null,
  refund: null,
  errorCode: null,
  warnings: [],
  expiresAt: null,
};

export function reduceProgress(state: JobProgress, event: JobEventRaw): JobProgress {
  const parsed = eventData.safeParse(event.data ?? {});
  if (!parsed.success) return state;
  const d = parsed.data;
  const next = { ...state, events: [...state.events, event] };
  switch (event.type) {
    case 'stage':
      return { ...next, stage: d.stage ?? state.stage, status: 'running' };
    case 'progress':
      return { ...next, stage: d.stage ?? state.stage, pct: Math.max(state.pct, d.pct ?? 0), status: 'running' };
    case 'question':
      // The cover-letter pause sends an empty list; the session status handles it.
      if (!Array.isArray(d.questions) || d.questions.length === 0) return next;
      return { ...next, questions: d.questions, expiresAt: d.expires_at ?? null, status: 'awaiting_input' };
    case 'warning':
      return { ...next, warnings: [...state.warnings, String(d.code)] };
    case 'cancelling':
      return { ...next, status: 'cancelling' };
    case 'cancelled':
      return { ...next, status: 'cancelled', refund: d.refund ?? null };
    case 'done':
      return { ...next, status: 'succeeded', pct: 100 };
    case 'error':
      return { ...next, status: 'failed', errorCode: d.code ?? null, refund: d.refund ?? null };
    default:
      return next;
  }
}

export function connectionOf(streamState: StreamState) {
  if (streamState === 'reconnecting' || streamState === 'polling') return streamState;
  if (streamState === 'auth' || streamState === 'notfound') return 'offline';
  return 'live';
}
