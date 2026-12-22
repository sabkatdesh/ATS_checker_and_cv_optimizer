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
import { useTurnstile } from './useTurnstile';

/** Covers the page instead of replacing it, so nothing typed is lost. */
export function ReauthDialog() {
  const { t } = useTranslation('auth');
  const { supabase } = useServices();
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

  return (
    <Dialog open blocking onOpenChange={() => {}} title={t('reauth.title')} description={t('reauth.body')}>
      <Form onSubmit={() => void submit()} busy={busy} error={failure} submit={t('signIn.submit')}>
        <p className="m-0 font-semibold wrap-anywhere">{email}</p>
        <Field label={t('password')}>
          {(p) => <Input {...p} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />}
        </Field>
        <div ref={captchaBox} />
      </Form>
      <Button variant="ghost" onClick={() => void signOut()}>{t('reauth.other')}</Button>
    </Dialog>
  );
}
