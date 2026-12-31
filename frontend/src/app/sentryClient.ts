// The only file that imports the reporting library, so it stays in its own chunk.
import { browserApiErrorsIntegration, globalHandlersIntegration, init as sentryInit, type ErrorEvent } from '@sentry/browser';

export function init(dsn: string, environment: string | undefined, release: string | undefined, scrub: (event: ErrorEvent) => ErrorEvent) {
  sentryInit({
    dsn,
    environment,
    release,
    defaultIntegrations: false,
    integrations: [globalHandlersIntegration(), browserApiErrorsIntegration()],
    maxBreadcrumbs: 0,
    tracesSampleRate: 0,
    beforeSend: (event) => scrub(event),
  });
}
