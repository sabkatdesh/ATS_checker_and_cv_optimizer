import { act, screen, waitFor, within } from '@testing-library/react';
import { PASSWORD, renderApp } from '../test/renderApp';
import { safeNext } from '../auth/safeNext';
import { parseAuthLink } from '../auth/authLink';

const path = (t: { router: { state: { location: { pathname: string; search: string } } } }) =>
  t.router.state.location.pathname + t.router.state.location.search;

it.each([
  ['/history?x=1', '/history?x=1'], ['//evil.example', '/'], ['/\\evil.example', '/'],
  ['https://evil.example', '/'], ['javascript:alert(1)', '/'], [null, '/'],
])('safeNext(%s) is %s', (raw, expected) => expect(safeNext(raw)).toBe(expected));

it('reads recovery, sign-up and expired links', () => {
  const link = (hash: string) => parseAuthLink(new URL(`http://x/auth/callback#${hash}`));
  expect(link('access_token=a&type=recovery')).toEqual({ kind: 'recovery' });
  expect(link('access_token=a&type=signup')).toEqual({ kind: 'signup' });
  expect(link('error=access_denied&error_code=otp_expired')).toEqual({ kind: 'error', reason: 'expired' });
  expect(parseAuthLink(new URL('http://x/history'))).toBeNull();
});

it('shows signed-out visitors the landing page with one heading and a way to sign up', async () => {
  await renderApp('/');
  expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('Watch your CV find the right words');
  expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
  expect(screen.getAllByRole('link', { name: /create/i }).length).toBeGreaterThan(0);
  expect(screen.getByText('Example')).toBeInTheDocument();
});

it('sends a signed-out visitor to sign in and back again', async () => {
  const t = await renderApp('/history');
  await t.user.type(await screen.findByLabelText('Email'), 'happy@example.test');
  expect(path(t)).toBe('/auth/sign-in?next=%2Fhistory');
  await t.user.type(screen.getByLabelText('Password'), PASSWORD);
  await t.user.click(screen.getByRole('button', { name: 'Sign in' }));
  await waitFor(() => expect(path(t)).toBe('/history'));
});

it('shows five navigation items, the mark without its name, and no Jobs', async () => {
  await renderApp('/', { as: 'happy' });
  const nav = await screen.findByRole('navigation', { name: 'Main' });
  expect(within(nav).getAllByRole('listitem')).toHaveLength(5);
  expect(within(nav).queryByText('Jobs')).not.toBeInTheDocument();
  expect(screen.getAllByRole('img', { name: 'CV Optimizer' }).length).toBeGreaterThan(0);
  expect(screen.queryByText('CV Optimizer')).not.toBeInTheDocument();
});

it('treats /jobs with the flag off like any wrong address', async () => {
  const t = await renderApp('/jobs', { as: 'happy' });
  expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument();
  await act(() => t.router.navigate('/nope'));
  expect(screen.getByRole('heading', { name: 'Page not found' })).toBeInTheDocument();
});

it('adds Jobs to the menu when the flag is on', async () => {
  const t = await renderApp('/', { as: 'happy', flags: { jobs_hub: true } });
  await t.user.click((await screen.findAllByRole('button', { name: 'More' }))[0]!);
  expect(within(await screen.findByRole('dialog')).getByRole('link', { name: 'Jobs' })).toBeInTheDocument();
});

it('says a wrong password plainly and a network failure differently', async () => {
  const t = await renderApp('/auth/sign-in');
  await t.user.type(await screen.findByLabelText('Email'), 'happy@example.test');
  await t.user.type(screen.getByLabelText('Password'), 'wrong-password');
  await t.user.click(screen.getByRole('button', { name: 'Sign in' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('email or password');
});

it('shows a network message when the auth server cannot be reached', async () => {
  const t = await renderApp('/auth/sign-in', { offlineApi: (p) => p.startsWith('/auth/') });
  await t.user.type(await screen.findByLabelText('Email'), 'happy@example.test');
  await t.user.type(screen.getByLabelText('Password'), PASSWORD);
  await t.user.click(screen.getByRole('button', { name: 'Sign in' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Check your connection');
});

it('focuses the first invalid field and explains it', async () => {
  const t = await renderApp('/auth/sign-up');
  await t.user.click(await screen.findByRole('button', { name: 'Create account' }));
  const email = screen.getByLabelText('Email');
  expect(email).toHaveFocus();
  expect(email).toHaveAccessibleDescription('Enter your email address');
});

it('asks a new account to check its email, without the address in the URL', async () => {
  const t = await renderApp('/auth/sign-up');
  await t.user.type(await screen.findByLabelText('Email'), 'fresh@example.test');
  await t.user.type(screen.getByLabelText('Password'), PASSWORD);
  await t.user.click(screen.getByRole('checkbox', { name: /18 or older/ }));
  await t.user.click(screen.getByRole('button', { name: 'Create account' }));
  expect(await screen.findByRole('heading', { name: 'Check your email' })).toBeInTheDocument();
  expect(path(t)).toBe('/auth/verify');
});

it('gives the same reset answer for any address', async () => {
  const t = await renderApp('/auth/reset');
  await t.user.type(await screen.findByLabelText('Email'), 'nobody@example.test');
  await t.user.click(screen.getByRole('button', { name: 'Send the link' }));
  expect(await screen.findByRole('status')).toHaveTextContent('If an account exists');
});

it('opens the new-password form from a recovery link', async () => {
  const t = await renderApp('/auth/callback', { as: 'happy', url: 'http://localhost/auth/callback#type=recovery' });
  expect(await screen.findByLabelText('New password')).toBeInTheDocument();
  expect(path(t)).toBe('/auth/update-password');
});

it('explains an expired link and offers a new one', async () => {
  await renderApp('/auth/callback', { url: 'http://localhost/auth/callback#error_code=otp_expired' });
  expect(await screen.findByRole('heading', { name: 'This link has expired' })).toBeInTheDocument();
  expect(screen.getByRole('link', { name: /sign in/i })).toBeInTheDocument();
});

it('hides Google unless it is switched on', async () => {
  await renderApp('/auth/sign-in');
  await screen.findByLabelText('Email');
  expect(screen.queryByRole('button', { name: /google/i })).not.toBeInTheDocument();
});

it('keeps the page and what was typed while the person signs in again', async () => {
  const t = await renderApp('/new', { as: 'happy' });
  const box = await screen.findByLabelText('Job post');
  await t.user.type(box, 'Half written job post');
  act(() => t.services.reportAuthLost());
  const dialog = await screen.findByRole('dialog', { name: 'Sign in again' });
  await t.user.type(within(dialog).getByLabelText('Password'), PASSWORD);
  await t.user.click(within(dialog).getByRole('button', { name: 'Sign in' }));
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  expect(screen.getByLabelText('Job post')).toHaveValue('Half written job post');
});

it('clears cached data when a different person signs in', async () => {
  const t = await renderApp('/credits', { as: 'happy' });
  expect(await screen.findByTestId('balance')).toHaveTextContent('64');
  await act(async () => {
    await t.services.supabase.auth.signInWithPassword({ email: 'insufficient@example.test', password: PASSWORD });
  });
  await waitFor(() => expect(screen.getByTestId('balance')).toHaveTextContent('3'));
});

it('signs out to the landing page', async () => {
  const t = await renderApp('/settings', { as: 'happy' });
  await t.user.click(await screen.findByRole('button', { name: 'Sign out' }));
  expect(await screen.findByRole('heading', { level: 1, name: /right words/ })).toBeInTheDocument();
});

it('shows the balance and ledger, and no way to pay yet', async () => {
  await renderApp('/credits', { as: 'happy' });
  expect(await screen.findByTestId('balance')).toHaveTextContent('64');
  expect(await screen.findByText('Welcome credits')).toBeInTheDocument();
  expect(screen.getByText('+64')).toBeInTheDocument();
  expect(screen.getByText('Coming soon')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /buy/i })).not.toBeInTheDocument();
});

it('offers Retry with a support code when a view cannot load', async () => {
  await renderApp('/profile', { as: 'broken' });
  expect(await screen.findByRole('button', { name: 'Try again' }, { timeout: 8000 })).toBeInTheDocument();
  expect(screen.getByText(/mock-request/)).toBeInTheDocument();
  expect(screen.queryByLabelText('Full name')).not.toBeInTheDocument();
}, 15000);

it('announces that the connection is gone and that it is back', async () => {
  await renderApp('/', { as: 'happy' });
  await screen.findByRole('navigation', { name: 'Main' });
  act(() => void window.dispatchEvent(new Event('offline')));
  expect(screen.getByText(/You are offline/)).toBeInTheDocument();
  act(() => void window.dispatchEvent(new Event('online')));
  expect(screen.queryByText(/You are offline/)).not.toBeInTheDocument();
});

it('survives a browser whose scrollTo returns a promise', async () => {
  const spy = vi.spyOn(window, 'scrollTo').mockImplementation((() => Promise.resolve()) as never);
  const t = await renderApp('/', { as: 'happy' });
  await screen.findByRole('navigation', { name: 'Main' });
  await act(() => t.router.navigate('/history'));
  expect(await screen.findByRole('heading', { level: 1, name: 'History' })).toBeInTheDocument();
  expect(screen.queryByText('This screen stopped working')).not.toBeInTheDocument();
  spy.mockRestore();
});

it('creates no account without the age and terms box', async () => {
  const t = await renderApp('/auth/sign-up');
  await t.user.type(await screen.findByLabelText('Email'), 'fresh@example.test');
  await t.user.type(screen.getByLabelText('Password'), PASSWORD);
  await t.user.click(screen.getByRole('button', { name: 'Create account' }));
  expect(screen.getByRole('alert')).toHaveTextContent('Tick the box');
  expect(path(t)).toBe('/auth/sign-up');
});
