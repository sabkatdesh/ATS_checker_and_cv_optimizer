import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import { useServices } from '../../app/context';
import { authErrorText } from '../authError';
import { Captcha } from '../Captcha';
import { useTurnstile } from '../useTurnstile';
import { AuthLayout, EmailField, Form } from './parts';

export function Component() {
  const { t } = useTranslation('auth');
  const { supabase, callbackUrl } = useServices();
  const { attach: captchaBox, ...captcha } = useTurnstile();
  const [email, setEmail] = useState('');
  const [error, setError] = useState<string | undefined>(undefined);
  const [failure, setFailure] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const emailRef = useRef<HTMLInputElement>(null);

  async function submit() {
    setFailure(null);
    const invalid = email.includes('@') ? undefined : t('errors.email');
    setError(invalid);
    if (invalid) return emailRef.current?.focus();
    if (captcha.required && !captcha.token) return setFailure(t('captcha'));
    setBusy(true);
    const { error: problem } = await supabase.auth.resetPasswordForEmail(email, { redirectTo: callbackUrl, captchaToken: captcha.token });
    setBusy(false);
    captcha.reset();
    // Only connection and rate problems are told apart, so accounts cannot be probed.
    if (problem && (problem.status === 429 || problem.name === 'AuthRetryableFetchError')) setFailure(authErrorText(problem));
    else setDone(true);
  }

  return (
    <AuthLayout title={t('reset.title')}>
      {done ? (
        <p role="status" className="m-0">{t('reset.done')}</p>
      ) : (
        <Form onSubmit={() => void submit()} busy={busy} error={failure} submit={t('reset.submit')}>
          <EmailField email={email} setEmail={setEmail} errors={{ email: error }} emailRef={emailRef} />
          <Captcha attach={captchaBox} failed={captcha.failed} retry={captcha.retry} />
        </Form>
      )}
      <Link to="/auth/sign-in" className="inline-flex min-h-11 items-center text-text">{t('verify.back')}</Link>
    </AuthLayout>
  );
}
