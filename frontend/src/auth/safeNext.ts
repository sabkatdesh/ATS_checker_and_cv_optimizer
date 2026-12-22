const HERE = 'https://same.invalid';

/** A path on this site, or "/". Stops a crafted link sending someone elsewhere. */
export function safeNext(raw: string | null): string {
  if (!raw || !raw.startsWith('/') || raw.includes('\\')) return '/';
  // Resolved as a browser would, which drops tabs and newlines inside a URL.
  const url = new URL(raw, HERE);
  if (url.origin !== HERE || url.pathname.startsWith('//')) return '/';
  return url.pathname + url.search + url.hash;
}
