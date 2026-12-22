import i18n from '../i18n';

/** Plain words for what Supabase reports. */
export function authErrorText(error: { status?: number; code?: string; name?: string }) {
  if (error.name === 'AuthRetryableFetchError' || error.status === 0) return i18n.t('auth:errors.network');
  if (error.status === 429) return i18n.t('auth:errors.rate');
  if (error.code === 'invalid_credentials') return i18n.t('auth:errors.credentials');
  return i18n.t('auth:errors.generic');
}
