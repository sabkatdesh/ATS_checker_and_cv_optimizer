import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router';
import { useAuth } from '../../auth/auth';
import { useDraft } from '../generate/useDraft';
import { loadTemplate, saveTemplate } from '../generate/templatePreference';

export const STEPS = ['job', 'source', 'look', 'price'] as const;
export type Step = (typeof STEPS)[number];
export const MIN_JD = 50;

export interface Choices {
  letter: boolean;
  tone: string;
  length: string;
  deep: boolean;
  /** Null until picked: the server then applies the profile's own choice. */
  accent: string | null;
  locale: string | null;
  picked: string | null;
}

/** The form lives here, above the steps; the step lives in the address, so Back works. */
export function useWizard() {
  const { userId } = useAuth();
  const [jd, setJd] = useDraft();
  const [params, setParams] = useSearchParams();
  const [form, setForm] = useState<Choices>(() => ({
    letter: false, tone: 'formal', length: 'short', deep: false, accent: null, locale: null,
    picked: loadTemplate(userId ?? ''),
  }));
  const asked = Math.min(STEPS.length, Math.max(1, Number(params.get('step')) || 1));
  // The post is kept in memory only, so after a reload there is nothing to continue with.
  const number = jd.trim().length < MIN_JD ? 1 : asked;

  useEffect(() => {
    if (!jd) return undefined;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [jd]);

  const set = (change: Partial<Choices>) => {
    // A colour belongs to the template it was picked for.
    const next = 'picked' in change ? { accent: null, ...change } : change;
    if (change.picked) saveTemplate(userId ?? '', change.picked);
    setForm((f) => ({ ...f, ...next }));
  };
  const go = (to: number) => setParams(to > 1 ? { step: String(to) } : {});

  return { jd, setJd, form, set, number, step: STEPS[number - 1]!, next: () => go(number + 1), back: () => go(number - 1) };
}
export type Wizard = ReturnType<typeof useWizard>;
