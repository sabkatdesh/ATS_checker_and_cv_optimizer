// The current access token for the job stream, which reconnects long after sign-in.
// forceRefresh asks Supabase for a new one (after a 401).
export async function getToken({ forceRefresh = false } = {}) {
  const { supabase } = await import('../config.js')
  if (forceRefresh) {
    const { data } = await supabase.auth.refreshSession()
    return data?.session?.access_token ?? null
  }
  const { data } = await supabase.auth.getSession()
  return data?.session?.access_token ?? null
}
