import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, Navigate, useSearchParams } from 'react-router';
import { useServices } from '../../app/context';
import { Button } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Input } from '../../components/ui/input';
import { useAuth } from '../auth';
import { authErrorText } from '../authError';
import { safeNext } from '../safeNext';
import { Captcha } from '../Captcha';
import { useTurnstile } from '../useTurnstile';
import { AuthLayout, EmailField, Form } from './parts';

export function GoogleButton() {
  const { t } = useTranslation('auth');
  const { supabase, callbackUrl } = useServices();
  if (import.meta.env.VITE_AUTH_GOOGLE !== '1') return null;
  return (
    <Button variant="secondary" size="lg" onClick={() => void supabase.auth.signInWithOAuth({ provider: 'google', options: { redirectTo: callbackUrl } })}>
      {t('google')}
    </Button>
  );
}

export function Component() {
  const { t } = useTranslation('auth');
  const { supabase } = useServices();
  const { status } = useAuth();
  const [params] = useSearchParams();
  const { attach: captchaBox, ...captcha } = useTurnstile();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [errors, setErrors] = useState<{ email?: string; password?: string }>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [unconfirmed, setUnconfirmed] = useState(false);
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  if (status === 'signed-in') return <Navigate to={safeNext(params.get('next'))} replace />;
  if (unconfirmed) return <Navigate to="/auth/verify" state={{ email }} />;

  async function submit() {
    const next = { email: email.includes('@') ? undefined : t('errors.email'), password: password ? undefined : t('errors.password') };
    setErrors(next);
    setFailure(null);
    if (next.email) return emailRef.current?.focus();
    if (next.password) return passwordRef.current?.focus();
    if (captcha.required && !captcha.token) return setFailure(t('captcha'));
    setBusy(true);
    const { error } = await supabase.auth.signInWithPassword({ email, password, options: { captchaToken: captcha.token } });
    setBusy(false);
    captcha.reset();
    if (error?.code === 'email_not_confirmed') setUnconfirmed(true);
    else if (error) setFailure(authErrorText(error));
  }

  return (
    <AuthLayout title={t('signIn.title')}>
      <GoogleButton />
      <Form onSubmit={() => void submit()} busy={busy} error={failure} submit={t('signIn.submit')}>
        <EmailField email={email} setEmail={setEmail} errors={errors} emailRef={emailRef} />
        <Field label={t('password')} error={errors.password}>
          {(p) => <Input {...p} ref={passwordRef} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />}
        </Field>
        <Captcha attach={captchaBox} failed={captcha.failed} retry={captcha.retry} />
      </Form>
      <p className="m-0 flex flex-wrap justify-between gap-x-4">
        <Link to="/auth/reset" className="inline-flex min-h-11 items-center text-text">{t('signIn.forgot')}</Link>
        <Link to="/auth/sign-up" className="inline-flex min-h-11 items-center text-text">{t('signIn.create')}</Link>
      </p>
    </AuthLayout>
  );
}
