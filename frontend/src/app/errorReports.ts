// Frontend errors: the kind of error, where in the code, which page. No text that could be a person's.
import type { ErrorEvent } from '@sentry/browser';

const ID = /\/[0-9a-f]{8}-[0-9a-f-]{27}|\/[A-Za-z0-9_-]{20,}/g;

const route = (url: string | undefined) => (url ? new URL(url, 'http://x').pathname.replace(ID, '/:id') : 'unknown');

/** A new event with only the allowed parts, so a new field in the library cannot leak. */
export function scrub(event: Partial<ErrorEvent>): ErrorEvent {
  return {
    type: undefined,
    event_id: event.event_id,
    timestamp: event.timestamp,
    platform: event.platform,
    level: event.level,
    release: event.release,
    environment: event.environment,
    debug_meta: event.debug_meta,
    tags: { route: route(event.request?.url) },
    exception: {
      values: (event.exception?.values ?? []).map((v) => ({
        type: v.type,
        stacktrace: {
          frames: (v.stacktrace?.frames ?? []).map((f) => ({ filename: f.filename, function: f.function, lineno: f.lineno, colno: f.colno })),
        },
      })),
    },
  };
}

/** Loaded after the page is ready, so a first visit does not pay for it. */
export function startErrorReports(env: Record<string, string | undefined> = import.meta.env) {
  const dsn = env.VITE_SENTRY_DSN;
  if (!dsn) return;
  const start = () =>
    void import('./sentryClient').then(({ init }) => init(dsn, env.VITE_APP_ENV, env.VITE_RELEASE, scrub)).catch(() => undefined);
  if (document.readyState === 'complete') start();
  else window.addEventListener('load', start, { once: true });
}
