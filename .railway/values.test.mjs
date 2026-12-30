import assert from 'node:assert/strict';
import { test } from 'node:test';
import { inputs, SECRET, stack } from './values.ts';

const env = {
  CVO_IMAGE_SHA: 'a'.repeat(40),
  CVO_APP_ORIGIN: 'https://example.test',
  CVO_API_DOMAIN: 'api.example.test',
  CVO_SUPABASE_URL: 'https://abc.supabase.co',
};
const prod = stack('production', inputs(env));
const staging = stack('staging', inputs(env));
const all = [...Object.values(prod), ...Object.values(staging)];

test('no secret is written down', () => {
  const secret = /PASSWORD|SECRET|_KEY|DSN|PEPPER|TOKEN|DB_URL|REDIS__URL|CRON_URL/;
  for (const service of all) {
    for (const [name, value] of Object.entries(service.env)) {
      if (secret.test(name)) assert.equal(value, SECRET, name);
    }
  }
});

test('only the API is reachable from outside', () => {
  for (const services of [prod, staging]) {
    for (const [name, service] of Object.entries(services)) {
      assert.equal(Boolean(service.domain), name === 'api', name);
    }
  }
});

test('the app runs a named commit, never a moving tag', () => {
  assert.match(prod.api.image, new RegExp(`^ghcr\\.io/.+:${'a'.repeat(40)}$`));
  assert.equal(prod.worker.image, prod.api.image);
  assert.throws(() => inputs({ ...env, CVO_IMAGE_SHA: 'latest' }), /CVO_IMAGE_SHA/);
  assert.throws(() => inputs({ ...env, CVO_APP_ORIGIN: '' }), /CVO_APP_ORIGIN/);
});

test('staging uses the fake model, has no backups and holds no model key', () => {
  assert.equal(staging.worker.env.LLM__DEFAULT_PROVIDER, 'fake');
  assert.equal(staging.cron, undefined);
  assert.equal(staging.worker.env.AWS_SECRET_ACCESS_KEY, undefined);
  assert.equal(prod.api.env.AWS_SECRET_ACCESS_KEY, undefined);
  assert.equal(prod.worker.env.AWS_SECRET_ACCESS_KEY, SECRET);
});

test('the limits the platform needs are set', () => {
  assert.equal(prod.api.env.PORT, '8080'); // the port Railway sends the domain to
  assert.equal(prod.api.env.QUEUE__SSE_CAP_S, '840');
  assert.equal(prod.api.env.API__CLIENT_IP_HEADER, 'X-Real-IP');
  assert.equal(prod.worker.env.RAILWAY_DEPLOYMENT_DRAINING_SECONDS, '75');
  assert.equal(prod.worker.env.RAILWAY_DEPLOYMENT_OVERLAP_SECONDS, '0');
});

test('traces and backup uploads get the settings they need', () => {
  for (const name of ['LANGFUSE__HOST', 'LANGFUSE__PROJECT_ID', 'LANGFUSE__SECRET_KEY']) {
    assert.equal(prod.api.env[name], SECRET, name);
    assert.equal(prod.worker.env[name], SECRET, name);
  }
  assert.equal(prod.api.env.LANGFUSE__PUBLIC_KEY, undefined);
  assert.equal(prod.cron.env.RCLONE_CONFIG_R2_NO_CHECK_BUCKET, 'true');
});
