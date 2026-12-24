// What a person would hit against the real API, found in review.
import { render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { sessionState } from '../api/contract';
import { safeNext } from '../auth/safeNext';
import { sampleJd } from '../mocks/fixtures';
import { renderApp } from '../test/renderApp';
import { loadTemplate, saveTemplate } from './generate/templatePreference';
import { ResultView } from './session/ResultView';

const jd = () => screen.findByLabelText('Job post');
const make = () => screen.findByRole('button', { name: /^Make my CV/ });
const gate = () => {
  let open = () => {};
  const wait = new Promise<void>((done) => (open = done));
  return { wait, open };
};

it('fills name, summary and work history from an imported CV, and keeps its languages on save', async () => {
  const t = await renderApp('/profile', { as: 'happy' });
  await t.user.click(await screen.findByRole('button', { name: 'Import a CV' }));
  const dialog = await screen.findByRole('dialog');
  await t.user.click(within(dialog).getByLabelText('CV text'));
  await t.user.paste('Experienced banker. '.repeat(10));
  await t.user.click(within(dialog).getByRole('button', { name: 'Read my CV' }));
  await waitFor(() => expect(screen.getByLabelText('Full name')).toHaveValue('Imported Person'), { timeout: 6000 });
  expect(screen.getByLabelText('Summary')).toHaveValue('Ten years in retail banking.');
  expect(screen.getByLabelText('GitHub')).toHaveValue('github.com/imported');
  const jobs = screen.getByRole('group', { name: 'Experience' });
  expect(within(jobs).getByLabelText('Company')).toHaveValue('Padma Bank');
  await t.user.click(screen.getByRole('button', { name: 'Save profile' }));
  await screen.findByText('Profile saved');
  expect(t.server.userFor('happy@example.test').profile).toMatchObject({ languages: [{ language: 'Bangla' }] });
}, 20000);

it('shows what came back after a running CV is stopped', async () => {
  const t = await renderApp('/new', { as: 'happy', stepMs: 400 });
  await t.user.click(await jd());
  await t.user.paste(sampleJd);
  await waitFor(async () => expect(await make()).toHaveTextContent('credits'));
  await t.user.click(await make());
  await t.user.click(await screen.findByRole('button', { name: 'Stop' }, { timeout: 4000 }));
  await t.user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Stop this CV' }));
  expect(await screen.findByText(/6 credits returned/, {}, { timeout: 6000 })).toBeInTheDocument();
  expect(screen.queryByText(/Cancelling/)).not.toBeInTheDocument();
}, 20000);

it('shows the saved letter again after leaving and coming back', async () => {
  const t = await renderApp('/new', { as: 'happy' });
  await t.user.click(await jd());
  await t.user.paste(sampleJd);
  await t.user.click(screen.getByLabelText('Add a cover letter'));
  await waitFor(async () => expect(await make()).toHaveTextContent('10 credits'));
  await t.user.click(await make());
  await t.user.click(await screen.findByRole('link', { name: 'Edit cover letter' }, { timeout: 4000 }));
  await t.user.type(await screen.findByLabelText('Cover letter'), ' Kind regards.');
  await t.user.click(screen.getByRole('button', { name: 'Save letter' }));
  await screen.findByText('Saved');
  const where = t.router.state.location.pathname;
  await t.router.navigate('/history');
  await screen.findByRole('heading', { name: 'History' });
  await t.router.navigate(where);
  expect(await screen.findByLabelText('Cover letter')).toHaveValue('Dear hiring manager,\n\nI am applying for this role. Kind regards.');
}, 20000);

it('does not start a CV before its price is on screen', async () => {
  const price = gate();
  const t = await renderApp('/new', { as: 'happy', delayApi: (p) => (p.endsWith('/price-quote') ? price.wait : undefined) });
  await t.user.click(await jd());
  await t.user.paste(sampleJd);
  await t.user.click(await make());
  expect(t.requests).not.toContain('POST /sessions/start');
  price.open();
  await waitFor(async () => expect(await make()).toBeEnabled());
});

it('keeps what was typed while a profile save was on its way', async () => {
  const saving = gate();
  let hold = false;
  const t = await renderApp('/profile', { as: 'happy', delayApi: (p) => (hold && p.endsWith('/profile') ? saving.wait : undefined) });
  const name = await screen.findByLabelText('Full name');
  await t.user.clear(name);
  await t.user.type(name, 'First');
  hold = true;
  await t.user.click(screen.getByRole('button', { name: 'Save profile' }));
  await t.user.type(name, ' Second');
  saving.open();
  await waitFor(() => expect(t.server.userFor('happy@example.test').profile).toMatchObject({ full_name: 'First' }));
  await waitFor(() => expect(screen.getByRole('button', { name: 'Save profile' })).not.toHaveAttribute('aria-busy', 'true'));
  expect(name).toHaveValue('First Second');
});

// The preview is covered in features/templates; here only the result text matters.
vi.mock('./templates/ResultPreview', () => ({ ResultPreview: () => null }));

it('uses the profile’s template until one is picked, and keeps picks to their owner', async () => {
  const t = await renderApp('/profile', { as: 'happy' });
  await screen.findByRole('option', { name: 'Modern Minimal' });
  await t.user.selectOptions(screen.getByLabelText('Default template'), 'modern-minimal');
  await t.user.click(screen.getByRole('button', { name: 'Save profile' }));
  await screen.findByText('Profile saved');
  await t.router.navigate('/new');
  expect(await screen.findByRole('button', { name: /Template: Modern Minimal/ })).toBeInTheDocument();
  saveTemplate('a', 'modern-minimal');
  expect(loadTemplate('b')).toBeNull();
});

it('says so when a finished CV has no file, and keeps the fit score', () => {
  const done = sessionState.parse({ thread_id: 'x', status: 'complete', pdf_url: null, eligibility_score: 72 });
  render(<MemoryRouter><ResultView session={done} /></MemoryRouter>);
  expect(screen.getByText(/could not make the file/i)).toBeInTheDocument();
  expect(screen.getByText(/Fit for this role: 72/)).toBeInTheDocument();
});

it.each(['/\t/evil.example', '/\n/evil.example', '/.//evil.example'])('never follows %j off the site', (raw) => {
  expect(safeNext(raw)).toBe('/');
});

it('goes straight to the app after a Google sign-in', async () => {
  const t = await renderApp('/auth/callback', { as: 'happy' });
  await waitFor(() => expect(t.router.state.location.pathname).toBe('/'));
});

it('offers Google again when a session runs out, without leaving the page', async () => {
  vi.stubEnv('VITE_AUTH_GOOGLE', '1');
  const opened = vi.spyOn(window, 'open').mockReturnValue(null);
  const t = await renderApp('/new', { as: 'happy' });
  await t.user.click(await jd());
  await t.services.supabase.auth.signOut({ scope: 'local' });
  const dialog = await screen.findByRole('dialog');
  await t.user.click(within(dialog).getByRole('button', { name: /Google/ }));
  await waitFor(() => expect(opened).toHaveBeenCalledWith(expect.stringContaining('provider=google'), '_blank', 'noopener'));
  vi.unstubAllEnvs();
});
