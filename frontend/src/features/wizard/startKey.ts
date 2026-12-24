// The Start key is made from what is being started, so two tabs with the same form make one job
// and nothing about it has to be written to the browser's storage.

const stable = (value: unknown): string => {
  if (Array.isArray(value)) return `[${value.map(stable).join(',')}]`;
  return value && typeof value === 'object'
    ? `{${Object.entries(value)
        .filter(([, v]) => v !== undefined)
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([k, v]) => `${JSON.stringify(k)}:${stable(v)}`)
        .join(',')}}`
    : JSON.stringify(value);
};

/** Undefined on plain http, which has no digest: the client then makes a random key. */
export async function startKey(userId: string, body: object, newestSessionId: string | null) {
  if (!globalThis.crypto?.subtle) return undefined;
  const bytes = new TextEncoder().encode(stable([userId, body, newestSessionId]));
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
}
