import { useTranslation } from 'react-i18next';
import { Navigate, useLocation } from 'react-router';
import { useAuth } from '../auth/auth';
import { ReauthDialog } from '../auth/ReauthDialog';
import { AppShell } from '../components/shell/AppShell';
import { ErrorState, Skeletons } from '../components/state/QueryState';
import { ApiError } from '../api/errors';
import { LandingPage } from '../features/landing/LandingPage';

function Waiting() {
  const { status, retry } = useAuth();
  const { t } = useTranslation();
  if (status !== 'error') return <div className="p-6"><Skeletons /></div>;
  return (
    <div className="mx-auto max-w-md p-6" aria-label={t('loading')}>
      <ErrorState error={new ApiError({ kind: 'network' })} onRetry={retry} />
    </div>
  );
}

/** Signed in (or expired, with the sign-in dialog on top) keeps the page; a new user starts fresh. */
function Signed() {
  const { userId } = useAuth();
  return (
    <>
      <AppShell key={userId} />
      <ReauthDialog />
    </>
  );
}

/** "/" is the landing page for visitors and Home for people; other pages ask them to sign in. */
export function RootGate() {
  const { status, left } = useAuth();
  const { pathname, search } = useLocation();
  if (status === 'loading' || status === 'error') return <Waiting />;
  if (status === 'signed-out') {
    if (pathname === '/') return <LandingPage />;
    return <Navigate to={left ? '/' : `/auth/sign-in?next=${encodeURIComponent(pathname + search)}`} replace />;
  }
  return <Signed />;
}
