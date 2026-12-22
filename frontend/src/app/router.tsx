import { lazy, Suspense, useContext } from 'react';
import type { RouteObject } from 'react-router';
import { NotFound, RouteError } from './errors';
import { FlagsContext } from './flags';
import { RootGate } from './guards';

const JobsPage = lazy(() => import('../features/jobs/JobsPage'));

/** A flagged page is indistinguishable from a wrong address and its code is not fetched. */
function Jobs() {
  return useContext(FlagsContext).jobs_hub ? (
    <Suspense fallback={null}>
      <JobsPage />
    </Suspense>
  ) : (
    <NotFound />
  );
}

const auth = (path: string, load: () => Promise<{ Component: React.ComponentType }>): RouteObject => ({ path, lazy: load, errorElement: <RouteError /> });

export const routes: RouteObject[] = [
  {
    path: '/',
    element: <RootGate />,
    errorElement: <RouteError />,
    hydrateFallbackElement: <div />,
    children: [
      {
        errorElement: <RouteError />,
        children: [
          { index: true, lazy: () => import('../features/home/HomePage') },
          { path: 'new', lazy: () => import('../features/generate/NewCvPage') },
          { path: 'sessions/:id', lazy: () => import('../features/session/SessionPage') },
          { path: 'history', lazy: () => import('../features/history/HistoryPage') },
          { path: 'cover-letters/:id?', lazy: () => import('../features/letters/CoverLetterPage') },
          { path: 'profile', lazy: () => import('../features/profile/ProfilePage') },
          { path: 'credits', lazy: () => import('../features/credits/CreditsPage') },
          { path: 'settings', lazy: () => import('../features/settings/SettingsPage') },
          { path: 'jobs', element: <Jobs /> },
          { path: '*', element: <NotFound /> },
        ],
      },
    ],
  },
  auth('/auth/sign-in', () => import('../auth/screens/SignIn')),
  auth('/auth/sign-up', () => import('../auth/screens/SignUp')),
  auth('/auth/verify', () => import('../auth/screens/Verify')),
  auth('/auth/reset', () => import('../auth/screens/Reset')),
  auth('/auth/update-password', () => import('../auth/screens/UpdatePassword')),
  auth('/auth/callback', () => import('../auth/screens/Callback')),
];
