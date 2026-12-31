import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useLocation } from 'react-router';
import { useServices } from '../../app/context';
import { Button } from '../../components/ui/button';
import { authErrorText } from '../authError';
import { Captcha } from '../Captcha';
import { useTurnstile } from '../useTurnstile';
import { AuthLayout } from './parts';

export function Component() {
  const { t } = useTranslation('auth');
  const { supabase, callbackUrl } = useServices();
  // The address travels in memory only, never in the URL.
  const email = (useLocation().state as { email?: string } | null)?.email;
  const { attach: captchaBox, ...captcha } = useTurnstile();
  const [wait, setWait] = useState(0);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    if (wait <= 0) return undefined;
    const timer = setTimeout(() => setWait(wait - 1), 1000);
    return () => clearTimeout(timer);
  }, [wait]);

  async function resend() {
    if (!email) return;
    if (captcha.required && !captcha.token) return setNote(t('captcha'));
    const { error } = await supabase.auth.resend({ type: 'signup', email, options: { emailRedirectTo: callbackUrl, captchaToken: captcha.token } });
    captcha.reset();
    setNote(error ? authErrorText(error) : t('verify.sent'));
    setWait(60);
  }

  return (
    <AuthLayout title={t('verify.title')}>
      <p className="m-0 wrap-anywhere">{email ? t('verify.body', { email }) : t('verify.bodyNoEmail')}</p>
      {email && (
        <>
          <Captcha attach={captchaBox} failed={captcha.failed} retry={captcha.retry} />
          <Button variant="secondary" disabled={wait > 0} onClick={() => void resend()}>
            {wait > 0 ? t('verify.wait', { seconds: wait }) : t('verify.resend')}
          </Button>
        </>
      )}
      <p role="status" className="m-0">{note}</p>
      <p className="m-0 text-muted">{t('verify.spam')}</p>
      <Link to="/auth/sign-up" className="inline-flex min-h-11 items-center text-text">{t('verify.change')}</Link>
      <Link to="/auth/sign-in" className="inline-flex min-h-11 items-center text-text">{t('verify.back')}</Link>
    </AuthLayout>
  );
}
