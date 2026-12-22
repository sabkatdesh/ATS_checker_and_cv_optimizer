import type { FormEvent, ReactNode, RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import { Logo } from '../../components/Logo';
import { Button } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Input } from '../../components/ui/input';

/** The first meeting with the product, so the name sits beside the mark. */
export function AuthLayout({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="min-h-dvh bg-field text-on-field">
      <header className="p-5">
        <Link to="/" className="inline-flex text-on-field no-underline">
          <Logo withName size={36} />
        </Link>
      </header>
      <main id="main" className="mx-auto w-full max-w-md px-4 pb-10">
        <div className="flex flex-col gap-4 rounded-xl bg-surface-1 p-6 text-text shadow-lg">
          <h1 className="m-0 text-2xl font-semibold">{title}</h1>
          {children}
        </div>
      </main>
    </div>
  );
}

interface CredentialProps {
  email: string;
  setEmail: (v: string) => void;
  errors: { email?: string; password?: string };
  emailRef?: RefObject<HTMLInputElement | null>;
  passwordRef?: RefObject<HTMLInputElement | null>;
}

export function EmailField({ email, setEmail, errors, emailRef }: Omit<CredentialProps, 'passwordRef'>) {
  const { t } = useTranslation('auth');
  return (
    <Field label={t('email')} error={errors.email}>
      {(p) => <Input {...p} ref={emailRef} type="email" name="email" autoComplete="email" inputMode="email" value={email} onChange={(e) => setEmail(e.target.value)} />}
    </Field>
  );
}

export function Form({ onSubmit, error, busy, submit, children }: { onSubmit: () => void; error?: string | null; busy: boolean; submit: string; children: ReactNode }) {
  return (
    <form
      noValidate
      className="flex flex-col gap-4"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        if (!busy) onSubmit();
      }}
    >
      {children}
      {error && (
        <p role="alert" className="m-0 font-semibold text-danger">
          {error}
        </p>
      )}
      <Button type="submit" size="lg" loading={busy}>
        {submit}
      </Button>
    </form>
  );
}
