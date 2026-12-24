// Timed generation runs and their event streams.
import type { SessionStatus } from '../api/contract.ts';
import type { Review } from './resultRoutes.ts';

interface Event {
  seq: number;
  type: string;
  data: Record<string, unknown>;
}

export interface Run {
  id: string;
  jobId: string;
  jd: string;
  price: number;
  templateId: string;
  paidTier: string;
  coverLetter: boolean;
  letter: string | null;
  status: SessionStatus;
  createdAt: string;
  asks: boolean;
  hold: boolean;
  fails: boolean;
  slow: number;
  refund?: { captured: number; released: number };
  reply?: unknown;
  review?: Review;
  letterJob?: { id: string; status: string; refund: { captured: number; released: number } | null };
  title?: string;
  company?: string;
  openClaims?: number;
  thumbnail?: string;
}

type Step = [type: string, data: Record<string, unknown>];
const stage = (name: string, pct: number): Step[] => [
  ['stage', { stage: name, label_key: `stage.${name}` }],
  ['progress', { stage: name, pct, message_key: `progress.${name}` }],
];
const TERMINAL = ['done', 'cancelled', 'error'];
const QUESTION = { id: 'q1', text: 'How large was the loan portfolio you managed?', hint: 'A rough figure is fine' };

export function createRuns(stepMs: number) {
  const logs = new Map<string, Event[]>();
  const listeners = new Map<string, Set<(e: Event) => void>>();
  const timers = new Map<string, ReturnType<typeof setTimeout>>();

  function emit(jobId: string, [type, data]: Step) {
    const log = logs.get(jobId) ?? [];
    const event = { seq: log.length + 1, type, data };
    logs.set(jobId, [...log, event]);
    listeners.get(jobId)?.forEach((send) => send(event));
  }

  function play(jobId: string, steps: (() => void)[], delay = stepMs) {
    const [next, ...rest] = steps;
    // Nothing left: leave alone any timer a step has just started.
    if (!next) return;
    clearTimeout(timers.get(jobId));
    timers.set(jobId, setTimeout(() => {
      next();
      play(jobId, rest, delay);
    }, delay));
  }

  function finish(run: Run) {
    const delay = stepMs * run.slow;
    const events: Step[] = [...stage('rewrite', 70), ...stage('verify', 90)];
    const steps = events.map((e) => () => emit(run.jobId, e));
    steps.push(() => {
      run.status = run.fails ? 'error' : 'complete';
      if (run.coverLetter) run.letter ??= 'Dear hiring manager,\n\nI am applying for this role.';
      emit(run.jobId, run.fails
        ? ['error', { code: 'LLM_UNAVAILABLE', message_key: 'error.llm', refund: { captured: 0, released: run.price } }]
        : ['done', { session_id: run.id, job_id: run.jobId }]);
    });
    play(run.jobId, steps, delay);
  }

  function start(init: Omit<Run, 'status' | 'createdAt' | 'letter'>): Run {
    const run: Run = { ...init, status: 'running', createdAt: new Date().toISOString(), letter: null };
    logs.set(run.jobId, []);
    const first: Step[] = [...stage('analysis', 10), ...stage('questions', 35)];
    const steps = first.map((e) => () => emit(run.jobId, e));
    steps.push(() => {
      if (!run.asks) return finish(run);
      run.status = 'awaiting_hitl';
      emit(run.jobId, ['question', {
        questions: [QUESTION],
        expires_at: new Date(Date.now() + 86_400_000).toISOString(),
      }]);
    });
    play(run.jobId, steps, stepMs * run.slow);
    return run;
  }

  const fields = (run: Run) => ({
    thread_id: run.id,
    status: run.status,
    job_description: run.jd,
    ats_score: run.status === 'complete' ? 81 : null,
    eligibility_score: 72,
    pdf_url: run.status === 'complete' ? '/sample-cv.pdf' : null,
    template_id: run.templateId,
    paid_tier: run.paidTier,
    domain: 'finance',
    cover_letter_requested: run.coverLetter,
    cover_letter_text: run.letter,
    cover_letter_pdf_url: null,
    created_at: run.createdAt,
    title: run.title ?? null,
    company: run.company ?? null,
    open_claims: run.openClaims ?? 0,
    thumbnail_url: run.thumbnail ?? null,
  });

  return {
    start,
    view: fields,
    state: (run: Run) => ({
      ...fields(run),
      questions: run.status === 'awaiting_hitl' ? [QUESTION] : [],
      expires_at: run.status === 'awaiting_hitl' ? new Date(Date.parse(run.createdAt) + 86_400_000).toISOString() : null,
      refund: run.refund ?? null,
      job_id: run.jobId,
      gaps: run.status === 'awaiting_hitl' ? ['How large was the loan portfolio you managed?'] : [],
      cover_letter_tone: null,
      cover_letter_length: null,
      letter_job: run.letterJob ?? null,
      pipeline: run.status === 'complete' ? { ats_before: 58, ats_after: 81, warnings: [] } : null,
    }),
    resume(run: Run) {
      run.status = 'running';
      if (!run.hold) finish(run);
    },
    complete(run: Run) {
      clearTimeout(timers.get(run.jobId));
      run.status = 'complete';
      emit(run.jobId, ['done', { session_id: run.id, job_id: run.jobId }]);
    },
    cancel(run: Run, refund: { captured: number; released: number }, after = 0, as: Run['status'] = 'cancelled') {
      clearTimeout(timers.get(run.jobId));
      run.status = as;
      run.refund = refund;
      const announce = () => emit(run.jobId, ['cancelled', { refund }]);
      // The real status flips before its last event is stored.
      if (after) timers.set(run.jobId, setTimeout(announce, after));
      else announce();
    },
    writeLetter(run: Run, jobId: string, hold: boolean) {
      logs.set(jobId, []);
      const steps = stage('cover_letter', 60).map((e) => () => emit(jobId, e));
      if (!hold) {
        steps.push(() => {
          run.letter = 'Dear hiring manager,\n\nI am applying for this role.';
          run.letterJob = { id: jobId, status: 'succeeded', refund: null };
          emit(jobId, ['done', { session_id: run.id, job_id: jobId }]);
        });
      }
      play(jobId, steps);
    },
    cancelLetter(run: Run, released: number) {
      const jobId = run.letterJob!.id;
      clearTimeout(timers.get(jobId));
      run.letterJob = { id: jobId, status: 'cancelled', refund: { captured: 0, released } };
      emit(jobId, ['cancelled', { refund: { captured: 0, released } }]);
    },
    addImport(jobId: string) {
      logs.set(jobId, []);
      play(jobId, [() => emit(jobId, ['done', { session_id: null, job_id: jobId }])]);
    },
    job(jobId: string, after: number) {
      const log = logs.get(jobId) ?? [];
      const last = log.at(-1)?.type;
      const status = last === 'done' ? 'succeeded' : last === 'cancelled' ? 'cancelled' : last === 'error' ? 'failed' : 'running';
      return { id: jobId, status, last_seq: log.length, events: log.filter((e) => e.seq > after) };
    },
    stream(jobId: string, after: number, signal: AbortSignal) {
      const encoder = new TextEncoder();
      let off = () => {};
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          const set = listeners.get(jobId) ?? new Set();
          listeners.set(jobId, set);
          let open = true;
          const close = () => {
            if (!open) return;
            open = false;
            set.delete(send);
            controller.close();
          };
          const send = (e: Event) => {
            if (!open || e.seq <= after) return;
            controller.enqueue(encoder.encode(`id: ${e.seq}\nevent: ${e.type}\ndata: ${JSON.stringify(e.data)}\n\n`));
            if (TERMINAL.includes(e.type)) close();
          };
          set.add(send);
          off = () => {
            open = false;
            set.delete(send);
          };
          signal.addEventListener('abort', close);
          (logs.get(jobId) ?? []).forEach(send);
        },
        cancel: () => off(),
      });
      return new Response(body, { headers: { 'content-type': 'text/event-stream', 'cache-control': 'no-cache' } });
    },
    close: () => timers.forEach(clearTimeout),
  };
}
