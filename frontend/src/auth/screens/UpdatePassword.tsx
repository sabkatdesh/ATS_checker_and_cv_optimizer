import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, Navigate } from 'react-router';
import { useServices } from '../../app/context';
import { buttonClass } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Input } from '../../components/ui/input';
import { useAuth } from '../auth';
import { authErrorText } from '../authError';
import { AuthLayout, Form } from './parts';

export function Component() {
  const { t } = useTranslation('auth');
  const { supabase } = useServices();
  const { status } = useAuth();
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | undefined>(undefined);
  const [failure, setFailure] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  if (status === 'signed-out') return <Navigate to="/auth/sign-in" replace />;

  async function submit() {
    const invalid = password.length >= 8 ? undefined : t('errors.short');
    setError(invalid);
    setFailure(null);
    if (invalid) return;
    setBusy(true);
    const { error: problem } = await supabase.auth.updateUser({ password });
    setBusy(false);
    if (problem) setFailure(authErrorText(problem));
    else setDone(true);
  }

  return (
    <AuthLayout title={t('update.title')}>
      {done ? (
        <>
          <p role="status" className="m-0">{t('update.done')}</p>
          <Link to="/" className={buttonClass()}>{t('callback.start')}</Link>
        </>
      ) : (
        <Form onSubmit={() => void submit()} busy={busy} error={failure} submit={t('update.submit')}>
          <Field label={t('newPassword')} hint={t('passwordHint')} error={error}>
            {(p) => <Input {...p} type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />}
          </Field>
        </Form>
      )}
    </AuthLayout>
  );
}
