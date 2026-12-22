import { lazy, Suspense } from 'react';
import { useTranslation } from 'react-i18next';
import { Navigate, useLocation } from 'react-router';
import { useAuth } from '../auth/auth';
import { ErrorState, Skeletons } from '../components/state/QueryState';
import { ApiError } from '../api/errors';

// Visitors never download the signed-in shell, and people signed in never download the landing page.
const AppShell = lazy(() => import('../components/shell/AppShell').then((m) => ({ default: m.AppShell })));
const LandingPage = lazy(() => import('../features/landing/LandingPage').then((m) => ({ default: m.LandingPage })));

const ReauthDialog = lazy(() => import('../auth/ReauthDialog').then((m) => ({ default: m.ReauthDialog })));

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
  const { userId, status } = useAuth();
  return (
    <>
      <Suspense fallback={null}>
        <AppShell key={userId} />
      </Suspense>
      {status === 'expired' && (
        <Suspense fallback={null}>
          <ReauthDialog />
        </Suspense>
      )}
    </>
  );
}

/** "/" is the landing page for visitors and Home for people; other pages ask them to sign in. */
export function RootGate() {
  const { status, left } = useAuth();
  const { pathname, search } = useLocation();
  if (status === 'loading' || status === 'error') return <Waiting />;
  if (status === 'signed-out') {
    if (pathname === '/') {
      return (
        <Suspense fallback={null}>
          <LandingPage />
        </Suspense>
      );
    }
    return <Navigate to={left ? '/' : `/auth/sign-in?next=${encodeURIComponent(pathname + search)}`} replace />;
  }
  return <Signed />;
}
