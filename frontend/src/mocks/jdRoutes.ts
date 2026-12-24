// The mock's job post routes: a file or text is judged by simple markers, enough for tests.
import * as r from '../api/resultContract.ts';
import { sampleJd } from './fixtures.ts';

interface Ctx {
  problem: (status: number, code: string, extras?: Record<string, unknown>) => Response;
  reply: (schema: { parse: (v: unknown) => unknown }, body: unknown, status?: number) => Response;
}

export async function jdRoute({ problem, reply }: Ctx, path: string, request: Request) {
  if (path === '/jd/check') {
    const { text } = (await request.json()) as { text: string };
    const valid = !text.startsWith('qwerty');
    return reply(r.jdCheck, { valid, reason: valid ? null : 'GIBBERISH', message: null, chars: text.length, unusual_instructions: false });
  }
  const file = (await request.formData()).get('file') as File | null;
  if (!file || file.name.startsWith('locked')) return problem(422, 'JD_FILE_LOCKED');
  return reply(r.jdFile, { text: sampleJd, source: 'pdf', chars: sampleJd.length });
}
