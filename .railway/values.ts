// What runs on Railway, as plain data, so it can be tested without an account.

/** Set once in the Railway dashboard and kept there. */
export const SECRET = Symbol('set in Railway');

export interface ServiceValues {
  image: string;
  start?: string;
  healthcheck?: string;
  domain?: string;
  volume?: string;
  env: Record<string, string | typeof SECRET>;
}

const REPO = 'ghcr.io/sabkatdesh/cv-optimizer';

export function inputs(environ: Record<string, string | undefined>) {
  const need = (name: string) => {
    const value = environ[name];
    if (!value) throw new Error(`${name} is not set`);
    return value;
  };
  const sha = need('CVO_IMAGE_SHA');
  if (!/^[0-9a-f]{40}$/.test(sha)) throw new Error('CVO_IMAGE_SHA must be a full commit id');
  return { sha, appOrigin: need('CVO_APP_ORIGIN'), apiDomain: need('CVO_API_DOMAIN'), supabaseUrl: need('CVO_SUPABASE_URL') };
}

export function stack(environment: string, input: ReturnType<typeof inputs>): Record<string, ServiceValues> {
  const prod = environment === 'production';
  const image = `${REPO}:${input.sha}`;
  const shared: ServiceValues['env'] = {
    ENV: prod ? 'prod' : 'staging',
    LLM__DEFAULT_PROVIDER: prod ? 'bedrock' : 'fake',
    AUTH__SUPABASE_URL: input.supabaseUrl,
    API__CORS_ORIGINS: input.appOrigin,
    API__CLIENT_IP_HEADER: 'X-Real-IP',
    QUEUE__SSE_CAP_S: '840',
    BONUS__IP_DAILY_MAX: '10',
    OPS__DAILY_LLM_USD: '3',
    OPS__MONTHLY_LLM_USD: '30',
    PAYMENTS__PROVIDER: 'null',
    PAYMENTS__BUY_CREDITS_LIVE: 'false',
    DB__DSN: SECRET,
    SUPABASE_SECRET_KEY: SECRET,
    REDIS__URL: SECRET,
    BONUS__HASH_PEPPER: SECRET,
    ...(prod ? { SENTRY_DSN: SECRET, LANGFUSE__HOST: SECRET, LANGFUSE__PROJECT_ID: SECRET, LANGFUSE__SECRET_KEY: SECRET } : {}),
  };
  const services: Record<string, ServiceValues> = {
    api: {
      image,
      start: 'python -m app.serve',
      healthcheck: '/health/ready',
      domain: input.apiDomain,
      env: { ...shared, PORT: '8080', RAILWAY_DEPLOYMENT_DRAINING_SECONDS: '30' },
    },
    worker: {
      image,
      start: 'python -m app.workers.worker',
      env: {
        ...shared,
        QUEUE__MAX_JOBS: '2',
        // It needs up to 55 s to finish, and two workers would use too many database connections.
        RAILWAY_DEPLOYMENT_DRAINING_SECONDS: '75',
        RAILWAY_DEPLOYMENT_OVERLAP_SECONDS: '0',
        ...(prod ? { AWS_ACCESS_KEY_ID: SECRET, AWS_SECRET_ACCESS_KEY: SECRET } : {}),
      },
    },
    redis: {
      image: 'redis:7.4-alpine',
      start:
        'sh -c \'redis-server --requirepass "$REDIS_PASSWORD" --maxmemory 128mb --maxmemory-policy noeviction --appendonly yes --dir /data\'',
      volume: '/data',
      env: { REDIS_PASSWORD: SECRET },
    },
  };
  if (prod) {
    services.cron = {
      image: `${REPO}-ops:${input.sha}`,
      env: {
        BACKUP_TARGET: 'r2:cvo-backups',
        STORAGE_SOURCE: 'storage:',
        HEALTH_URL: `https://${input.apiDomain}/health/deep`,
        AGE_RECIPIENTS: SECRET,
        BACKUP_DB_URL: SECRET,
        SENTRY_CRON_URL: SECRET,
        RCLONE_CONFIG_R2_TYPE: 's3',
        RCLONE_CONFIG_R2_PROVIDER: 'Cloudflare',
        // The token is limited to one bucket, so it may not check or create buckets.
        RCLONE_CONFIG_R2_NO_CHECK_BUCKET: 'true',
        RCLONE_CONFIG_R2_ENDPOINT: SECRET,
        RCLONE_CONFIG_R2_ACCESS_KEY_ID: SECRET,
        RCLONE_CONFIG_R2_SECRET_ACCESS_KEY: SECRET,
        RCLONE_CONFIG_STORAGE_TYPE: 's3',
        RCLONE_CONFIG_STORAGE_PROVIDER: 'Other',
        RCLONE_CONFIG_STORAGE_REGION: 'ap-southeast-1',
        RCLONE_CONFIG_STORAGE_ENDPOINT: SECRET,
        RCLONE_CONFIG_STORAGE_ACCESS_KEY_ID: SECRET,
        RCLONE_CONFIG_STORAGE_SECRET_ACCESS_KEY: SECRET,
      },
    };
  }
  return services;
}
