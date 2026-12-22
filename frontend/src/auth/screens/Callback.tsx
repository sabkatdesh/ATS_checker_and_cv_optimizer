import { useTranslation } from 'react-i18next';
import { Link, Navigate } from 'react-router';
import { useServices } from '../../app/context';
import { buttonClass } from '../../components/ui/button';
import { useAuth } from '../auth';
import { AuthLayout } from './parts';

export function Component() {
  const { t } = useTranslation('auth');
  const { link } = useServices();
  const { status } = useAuth();

  if (link?.kind === 'error') {
    return (
      <AuthLayout title={t('callback.expiredTitle')}>
        <p className="m-0">{t('callback.expiredBody')}</p>
        <Link to="/auth/sign-in" className={buttonClass()}>{t('signIn.submit')}</Link>
      </AuthLayout>
    );
  }
  if (status === 'loading') return null;
  if (status === 'signed-out') return <Navigate to="/auth/sign-in" replace />;
  if (link?.kind === 'recovery') return <Navigate to="/auth/update-password" replace />;
  // Only an email link has something to confirm; a Google sign-in comes back without a type.
  if (link?.kind !== 'signup') return <Navigate to="/" replace />;
  return (
    <AuthLayout title={t('callback.confirmedTitle')}>
      <p className="m-0">{t('callback.confirmedBody')}</p>
      <Link to="/" className={buttonClass()}>{t('callback.start')}</Link>
    </AuthLayout>
  );
}
