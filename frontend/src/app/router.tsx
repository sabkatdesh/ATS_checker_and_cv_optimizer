import { lazy, Suspense, useContext } from 'react';
import type { RouteObject } from 'react-router';
import { withStrings } from '../i18n/lazy';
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
          { path: 'new', lazy: withStrings(() => import('../features/wizard/WizardPage'), 'wizard', 'templates') },
          { path: 'sessions/:id', lazy: withStrings(() => import('../features/session/SessionPage'), 'live', 'result', 'review', 'letter', 'templates') },
          { path: 'history', lazy: withStrings(() => import('../features/history/HistoryPage'), 'result') },
          { path: 'cover-letters/:id?', lazy: withStrings(() => import('../features/letters/CoverLetterPage'), 'letter', 'live', 'result') },
          { path: 'profile', lazy: withStrings(() => import('../features/profile/ProfilePage'), 'profile', 'templates') },
          { path: 'credits', lazy: () => import('../features/credits/CreditsPage') },
          { path: 'settings', lazy: withStrings(() => import('../features/settings/SettingsPage'), 'account') },
          { path: 'jobs', element: <Jobs /> },
          { path: 'admin', lazy: withStrings(() => import('../features/admin/AdminPage'), 'admin') },
          { path: '*', element: <NotFound /> },
        ],
      },
    ],
  },
  auth('/legal/privacy', () => import('../features/legal/PrivacyPage')),
  auth('/legal/terms', () => import('../features/legal/TermsPage')),
  auth('/legal/data', () => import('../features/legal/DataPage')),
  auth('/auth/sign-in', () => import('../auth/screens/SignIn')),
  auth('/auth/sign-up', () => import('../auth/screens/SignUp')),
  auth('/auth/verify', () => import('../auth/screens/Verify')),
  auth('/auth/reset', () => import('../auth/screens/Reset')),
  auth('/auth/update-password', () => import('../auth/screens/UpdatePassword')),
  auth('/auth/callback', () => import('../auth/screens/Callback')),
];
