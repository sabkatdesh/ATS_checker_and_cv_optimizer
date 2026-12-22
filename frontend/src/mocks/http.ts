// `npm run mock`: the stand-in API and auth server on http://localhost:4190.
import { createServer } from 'node:http';
import { Readable } from 'node:stream';
import { createMockServer } from './server.ts';

const port = Number(process.env.MOCK_PORT ?? 4190);
const mock = createMockServer({ stepMs: Number(process.env.MOCK_STEP_MS ?? 900) });

createServer(async (req, res) => {
  const cors = {
    'access-control-allow-origin': req.headers.origin ?? '*',
    'access-control-allow-headers': req.headers['access-control-request-headers'] ?? '*',
    'access-control-allow-methods': 'GET,POST,PUT,OPTIONS',
  };
  if (req.method === 'OPTIONS') {
    res.writeHead(204, cors).end();
    return;
  }
  const abort = new AbortController();
  res.on('close', () => abort.abort());
  const chunks: Buffer[] = [];
  for await (const chunk of req) chunks.push(chunk as Buffer);
  const headers = new Headers();
  for (const [key, value] of Object.entries(req.headers)) if (typeof value === 'string') headers.set(key, value);
  const response = await mock.handle(
    new Request(`http://localhost:${port}${req.url}`, {
      method: req.method,
      headers,
      body: chunks.length ? Buffer.concat(chunks) : undefined,
      signal: abort.signal,
    }),
  );
  res.writeHead(response.status, { ...Object.fromEntries(response.headers), ...cors });
  if (!response.body) {
    res.end();
    return;
  }
  Readable.fromWeb(response.body as Parameters<typeof Readable.fromWeb>[0]).on('error', () => res.end()).pipe(res);
}).listen(port, () => process.stdout.write(`Mock API on http://localhost:${port}\n`));
