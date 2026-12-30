import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, Navigate, useNavigate } from 'react-router';
import { useServices } from '../../app/context';
import { Field } from '../../components/ui/field';
import { Input } from '../../components/ui/input';
import { useAuth } from '../auth';
import { authErrorText } from '../authError';
import { Captcha } from '../Captcha';
import { useTurnstile } from '../useTurnstile';
import { AuthLayout, EmailField, Form } from './parts';
import { GoogleButton } from './SignIn';

export function Component() {
  const { t } = useTranslation('auth');
  const { supabase, callbackUrl } = useServices();
  const { status } = useAuth();
  const navigate = useNavigate();
  const { attach: captchaBox, ...captcha } = useTurnstile();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [errors, setErrors] = useState<{ email?: string; password?: string }>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [agreed, setAgreed] = useState(false);
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  if (status === 'signed-in') return <Navigate to="/" replace />;

  async function submit() {
    const next = { email: email.includes('@') ? undefined : t('errors.email'), password: password.length >= 8 ? undefined : t('errors.short') };
    setErrors(next);
    setFailure(null);
    if (next.email) return emailRef.current?.focus();
    if (next.password) return passwordRef.current?.focus();
    if (!agreed) return setFailure(t('consent.needed'));
    if (captcha.required && !captcha.token) return setFailure(t('captcha'));
    setBusy(true);
    const { data, error } = await supabase.auth.signUp({ email, password, options: { emailRedirectTo: callbackUrl, captchaToken: captcha.token } });
    setBusy(false);
    captcha.reset();
    if (error) setFailure(authErrorText(error));
    else if (!data.session) void navigate('/auth/verify', { state: { email } });
  }

  return (
    <AuthLayout title={t('signUp.title')}>
      <GoogleButton />
      <Form onSubmit={() => void submit()} busy={busy} error={failure} submit={t('signUp.submit')}>
        <EmailField email={email} setEmail={setEmail} errors={errors} emailRef={emailRef} />
        <Field label={t('password')} hint={t('passwordHint')} error={errors.password}>
          {(p) => <Input {...p} ref={passwordRef} type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />}
        </Field>
        <label className="flex min-h-11 cursor-pointer items-start gap-3">
          <input type="checkbox" className="mt-1 size-5 shrink-0 accent-accent" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />
          {t('consent.label')}
        </label>
        <p className="m-0 flex flex-wrap gap-x-4">
          <Link to="/legal/terms" target="_blank" className="inline-flex min-h-11 items-center text-text">{t('consent.terms')}</Link>
          <Link to="/legal/privacy" target="_blank" className="inline-flex min-h-11 items-center text-text">{t('consent.privacy')}</Link>
        </p>
        <Captcha attach={captchaBox} failed={captcha.failed} retry={captcha.retry} />
      </Form>
      <Link to="/auth/sign-in" className="inline-flex min-h-11 items-center text-text">{t('signUp.signIn')}</Link>
    </AuthLayout>
  );
}
