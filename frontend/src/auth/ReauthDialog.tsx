import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useServices } from '../app/context';
import { Button } from '../components/ui/button';
import { Dialog } from '../components/ui/dialog';
import { Field } from '../components/ui/field';
import { Input } from '../components/ui/input';
import { useAuth } from './auth';
import { authErrorText } from './authError';
import { Form } from './screens/parts';
import { Captcha } from './Captcha';
import { useTurnstile } from './useTurnstile';

/** Covers the page instead of replacing it, so nothing typed is lost. */
export function ReauthDialog() {
  const { t } = useTranslation('auth');
  const { supabase, callbackUrl } = useServices();
  const { status, email, signOut } = useAuth();
  const { attach: captchaBox, ...captcha } = useTurnstile();
  const [password, setPassword] = useState('');
  const [failure, setFailure] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (status !== 'expired') return null;

  async function submit() {
    if (!password) return setFailure(t('errors.password'));
    setBusy(true);
    const { error } = await supabase.auth.signInWithPassword({ email: email ?? '', password, options: { captchaToken: captcha.token } });
    setBusy(false);
    captcha.reset();
    if (error) setFailure(authErrorText(error));
    else {
      setPassword('');
      setFailure(null);
    }
  }

  // A new tab: a redirect here would throw away what was typed.
  async function google() {
    const { data, error } = await supabase.auth.signInWithOAuth({ provider: 'google', options: { redirectTo: callbackUrl, skipBrowserRedirect: true } });
    if (error) return setFailure(authErrorText(error));
    window.open(data.url, '_blank', 'noopener');
  }

  return (
    <Dialog open blocking onOpenChange={() => {}} title={t('reauth.title')} description={t('reauth.body')}>
      <Form onSubmit={() => void submit()} busy={busy} error={failure} submit={t('signIn.submit')}>
        <p className="m-0 font-semibold wrap-anywhere">{email}</p>
        <Field label={t('password')}>
          {(p) => <Input {...p} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />}
        </Field>
        <Captcha attach={captchaBox} failed={captcha.failed} retry={captcha.retry} />
      </Form>
      {import.meta.env.VITE_AUTH_GOOGLE === '1' && (
        <Button variant="secondary" onClick={() => void google()}>{t('google')}</Button>
      )}
      <Button variant="ghost" onClick={() => void signOut()}>{t('reauth.other')}</Button>
    </Dialog>
  );
}
