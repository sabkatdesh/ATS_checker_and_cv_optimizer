import { act, screen, waitFor, within } from '@testing-library/react';
import { renderApp } from '../test/renderApp';
import { startButton, walkTo } from './wizard/steps';

const jd = () => screen.findByLabelText('Job post');

async function start(as: string, options = {}) {
  const t = await renderApp('/new', { as, ...options });
  await walkTo(t.user, 'price');
  await t.user.click(await startButton());
  return t;
}

it('makes a CV from start to finish', async () => {
  const t = await start('happy');
  expect(await screen.findByRole('link', { name: 'Download CV' }, { timeout: 4000 })).toBeInTheDocument();
  expect(t.router.state.location.pathname).toMatch(/^\/sessions\//);
  expect(screen.getByText('81')).toBeInTheDocument();
}, 15000);

it('keeps the job post when the person leaves and comes back', async () => {
  const t = await renderApp('/new', { as: 'happy' });
  await t.user.type(await jd(), 'Draft text');
  await act(() => t.router.navigate('/history'));
  await act(() => t.router.navigate('/new'));
  expect(await jd()).toHaveValue('Draft text');
});

it('asks a question, then finishes after the answer', async () => {
  const t = await start('questions');
  const answer = await screen.findByLabelText(/loan portfolio/, {}, { timeout: 6000 });
  await t.user.type(answer, 'About 20 crore');
  await t.user.click(screen.getByRole('button', { name: 'Send answers' }));
  expect(await screen.findByRole('link', { name: 'Download CV' }, { timeout: 8000 })).toBeInTheDocument();
}, 20000);

it('asks before stopping, then shows the refund', async () => {
  const t = await start('stop', { stepMs: 20 });
  await screen.findByLabelText(/loan portfolio/, {}, { timeout: 6000 });
  await t.user.click(screen.getByRole('button', { name: 'Stop' }));
  const dialog = await screen.findByRole('dialog');
  expect(dialog).toHaveTextContent('analysis fee');
  await t.user.click(within(dialog).getByRole('button', { name: 'Stop this CV' }));
  expect(await screen.findByText(/6 credits returned/, {}, { timeout: 6000 })).toBeInTheDocument();
}, 20000);

it('offers the run in progress on Home after a reload', async () => {
  const t = await start('stop', { stepMs: 20 });
  await waitFor(() => expect(t.router.state.location.pathname).toMatch(/sessions/));
  await act(() => t.router.navigate('/'));
  expect(await screen.findByRole('link', { name: 'Open it' })).toBeInTheDocument();
});

it('lists past CVs with a status in words and opens one', async () => {
  const t = await start('happy');
  await screen.findByRole('link', { name: 'Download CV' }, { timeout: 4000 });
  await act(() => t.router.navigate('/history'));
  const row = await screen.findByRole('button', { name: /Senior Relationship Manager/ });
  expect(row).toHaveTextContent('Ready');
  expect(row).toHaveAttribute('aria-expanded', 'false');
  await t.user.click(row);
  expect(screen.getByRole('link', { name: 'Download CV' })).toBeInTheDocument();
}, 15000);

it('shows an error, not an empty history, when the list fails', async () => {
  await renderApp('/history', { as: 'happy', offlineApi: (p) => p === '/sessions' });
  expect(await screen.findByRole('button', { name: 'Try again' }, { timeout: 8000 })).toBeInTheDocument();
  expect(screen.queryByText(/No CVs yet/)).not.toBeInTheDocument();
}, 15000);

it('saves an edited cover letter and keeps it after a failed save', async () => {
  let fail = true;
  const t = await renderApp('/new', { as: 'happy', offlineApi: (p) => fail && p.endsWith('/cover-letter') });
  await walkTo(t.user, 'price');
  await t.user.click(screen.getByLabelText('Cover letter'));
  const button = await startButton();
  await waitFor(() => expect(button).toHaveTextContent('10 credits'));
  await t.user.click(button);
  await t.user.click(await screen.findByRole('link', { name: 'Edit cover letter' }, { timeout: 4000 }));
  const letter = await screen.findByLabelText('Cover letter');
  await t.user.type(letter, ' Kind regards.');
  await t.user.click(screen.getByRole('button', { name: 'Save letter' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Check your connection');
  expect(screen.getByLabelText('Cover letter')).toHaveValue('Dear hiring manager,\n\nI am applying for this role. Kind regards.');
  fail = false;
  await t.user.click(screen.getByRole('button', { name: 'Save letter' }));
  expect(await screen.findByText('Saved')).toBeInTheDocument();
}, 20000);

it('picks a template with the keyboard', async () => {
  const t = await renderApp('/new', { as: 'happy' });
  await walkTo(t.user, 'look');
  const classic = await screen.findByRole('radio', { name: /^Classic/ });
  classic.focus();
  await t.user.keyboard('{ArrowDown}');
  expect(classic).not.toBeChecked();
  expect(document.activeElement).toBeChecked();
});
