import { useCallback, useEffect, useRef, useState } from 'react';

interface Turnstile {
  render(el: HTMLElement, options: Record<string, unknown>): string;
  reset(id: string): void;
  remove(id: string): void;
}
declare global {
  interface Window {
    turnstile?: Turnstile;
  }
}

const SRC = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';

/** A captcha only when a site key is configured; tokens are single use. */
export function useTurnstile() {
  const siteKey = import.meta.env.VITE_TURNSTILE_SITE_KEY;
  const [element, setElement] = useState<HTMLDivElement | null>(null);
  const [token, setToken] = useState<string | undefined>(undefined);
  const widget = useRef<string | null>(null);

  useEffect(() => {
    if (!siteKey || !element) return undefined;
    let cancelled = false;
    const draw = () => {
      if (cancelled || !window.turnstile || widget.current) return;
      widget.current = window.turnstile.render(element, {
        sitekey: siteKey,
        callback: (t: string) => setToken(t),
        'expired-callback': () => setToken(undefined),
      });
    };
    if (window.turnstile) draw();
    else {
      const script = document.querySelector<HTMLScriptElement>(`script[src="${SRC}"]`) ?? document.head.appendChild(Object.assign(document.createElement('script'), { src: SRC, async: true }));
      script.addEventListener('load', draw);
    }
    return () => {
      cancelled = true;
      if (widget.current) window.turnstile?.remove(widget.current);
      widget.current = null;
    };
  }, [siteKey, element]);

  const reset = useCallback(() => {
    setToken(undefined);
    if (widget.current) window.turnstile?.reset(widget.current);
  }, []);

  return { attach: setElement, token, reset, required: !!siteKey };
}
