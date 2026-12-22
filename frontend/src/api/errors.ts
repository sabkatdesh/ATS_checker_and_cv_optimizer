import i18n from '../i18n/index.ts';

export interface ApiResult {
  ok: boolean;
  status: number;
  data: Record<string, unknown>;
}

export type ApiErrorKind = 'problem' | 'http' | 'network' | 'timeout' | 'auth' | 'contract';

export class ApiError extends Error {
  kind: ApiErrorKind;
  status: number;
  code: string | null;
  detail: string | null;
  requestId: string | null;
  retryAfter: number | null;
  extras: Record<string, unknown>;

  constructor(init: {
    kind: ApiErrorKind;
    status?: number;
    code?: string | null;
    detail?: string | null;
    requestId?: string | null;
    retryAfter?: number | null;
    extras?: Record<string, unknown>;
    message?: string;
  }) {
    super(init.message ?? init.code ?? init.kind);
    this.name = 'ApiError';
    this.kind = init.kind;
    this.status = init.status ?? 0;
    this.code = init.code ?? null;
    this.detail = init.detail ?? null;
    this.requestId = init.requestId ?? null;
    this.retryAfter = init.retryAfter ?? null;
    this.extras = init.extras ?? {};
  }
}

const waitText = (seconds: number) =>
  seconds >= 3600 ? `${Math.ceil(seconds / 3600)}h` : `${Math.max(1, Math.ceil(seconds / 60))}m`;

/** Text for a server code with its extras, or null when the code has none. */
function codeText(code: unknown, data: Record<string, unknown>): string | null {
  if (typeof code !== 'string' || !i18n.exists(`errors:${code}`)) return null;
  if (code === 'INSUFFICIENT_CREDITS' && data.credits_required == null) {
    return i18n.t('errors:INSUFFICIENT_CREDITS_UNKNOWN');
  }
  return i18n.t(`errors:${code}` as 'errors:generic', {
    required: data.credits_required,
    available: data.credits_available,
    price: data.price,
    wait: waitText(Number(data.retry_after ?? 60)),
  });
}

/** Text for a raw response. `detail` lists from validation are never shown. */
export function errorMessage({ status, data }: Pick<ApiResult, 'status' | 'data'>, fallback: string): string {
  if (status === 0) return i18n.t('errors:network');
  return codeText(data.code, data) ?? (typeof data.detail === 'string' && data.detail ? data.detail : fallback);
}

/** Text for anything thrown. An unknown error never shows its own message. */
export function errorText(error: unknown, fallback = i18n.t('errors:generic')): string {
  if (!(error instanceof ApiError)) return fallback;
  if (error.kind === 'network' || error.kind === 'timeout' || error.kind === 'auth' || error.kind === 'contract') {
    return i18n.t(`errors:${error.kind}`);
  }
  return codeText(error.code, { retry_after: error.retryAfter, ...error.extras }) ?? error.detail ?? fallback;
}
