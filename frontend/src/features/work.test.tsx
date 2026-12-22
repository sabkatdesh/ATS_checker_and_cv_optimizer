import { act, screen, waitFor, within } from '@testing-library/react';
import { sampleJd } from '../mocks/fixtures';
import { renderApp } from '../test/renderApp';

const jd = () => screen.findByLabelText('Job post');
const generate = () => screen.findByRole('button', { name: /^Make my CV/ });

async function start(as: string, options = {}) {
  const t = await renderApp('/new', { as, ...options });
  await t.user.click(await jd());
  await t.user.paste(sampleJd);
  const button = await generate();
  await waitFor(() => expect(button).toHaveTextContent('credits'));
  await t.user.click(button);
  return t;
}

it('needs 50 characters of job post before it starts', async () => {
  const t = await renderApp('/new', { as: 'happy' });
  await t.user.type(await jd(), 'Too short');
  await waitFor(async () => expect(await generate()).toBeEnabled());
  await t.user.click(await generate());
  expect(screen.getByLabelText('Job post')).toHaveAccessibleDescription(/at least 50/);
  expect(t.requests).not.toContain('POST /sessions/start');
});

it('makes a CV from start to finish', async () => {
  const t = await start('happy');
  expect(await screen.findByRole('link', { name: 'Download CV' }, { timeout: 4000 })).toBeInTheDocument();
  expect(t.router.state.location.pathname).toMatch(/^\/sessions\//);
  expect(screen.getByText('81')).toBeInTheDocument();
}, 15000);

it('sends one request for a double tap and never stores the job post', async () => {
  const t = await renderApp('/new', { as: 'happy', stepMs: 50 });
  await t.user.click(await jd());
  await t.user.paste(sampleJd);
  const button = await generate();
  await waitFor(() => expect(button).toHaveTextContent('credits'));
  await t.user.dblClick(button);
  await waitFor(() => expect(t.router.state.location.pathname).toMatch(/sessions/));
  expect(t.requests.filter((r) => r === 'POST /sessions/start')).toHaveLength(1);
  expect(JSON.stringify(localStorage)).not.toContain('Relationship Manager for SME');
});

it('keeps the job post when the person leaves and comes back', async () => {
  const t = await renderApp('/new', { as: 'happy' });
  await t.user.type(await jd(), 'Draft text');
  await act(() => t.router.navigate('/history'));
  await act(() => t.router.navigate('/new'));
  expect(await jd()).toHaveValue('Draft text');
});

it('says how many credits are missing', async () => {
  await start('insufficient');
  expect(await screen.findByRole('alert')).toHaveTextContent('You need 8 credits, you have 3.');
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
  await t.user.click(await jd());
  await t.user.paste(sampleJd);
  await t.user.click(screen.getByLabelText('Add a cover letter'));
  const button = await generate();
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
  await t.user.click(await screen.findByRole('button', { name: /Template: Classic/ }));
  const dialog = await screen.findByRole('dialog', { name: 'Choose a template' });
  const classic = await within(dialog).findByRole('radio', { name: /Classic/ });
  classic.focus();
  await t.user.keyboard('{ArrowDown}');
  expect(within(dialog).getByRole('radio', { name: /Modern/ })).toBeChecked();
  await t.user.keyboard('{Escape}');
  expect(screen.getByRole('button', { name: /Template: Modern/ })).toHaveFocus();
});
