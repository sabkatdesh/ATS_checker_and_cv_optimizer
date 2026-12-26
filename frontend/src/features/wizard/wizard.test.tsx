import { act, screen, waitFor } from '@testing-library/react';
import { sampleJd } from '../../mocks/fixtures';
import { renderApp } from '../../test/renderApp';
import { startKey } from './startKey';
import { jdBox, next, startButton, step, walkTo } from './steps';

const starts = (requests: string[]) => requests.filter((r) => r === 'POST /sessions/start');

it('asks for a long enough job post before it moves on', async () => {
  const t = await renderApp('/new', { as: 'happy' });
  await t.user.type(await jdBox(), 'Too short');
  await next(t.user);
  expect(await jdBox()).toHaveAccessibleDescription(/at least 50/);
  expect(t.requests).not.toContain('POST /jd/check');
});

it('shows why the server refused a job post', async () => {
  const t = await renderApp('/new', { as: 'happy' });
  await t.user.click(await jdBox());
  await t.user.paste('qwerty asdf '.repeat(10));
  await next(t.user);
  await waitFor(async () => expect(await jdBox()).toHaveAccessibleDescription(/does not look like a job post/));
});

it('puts the text of an uploaded file in the box without starting', async () => {
  const t = await renderApp('/new', { as: 'happy' });
  await jdBox();
  await t.user.upload(screen.getByLabelText('Upload a file'), new File(['%PDF'], 'post.pdf', { type: 'application/pdf' }));
  await waitFor(async () => expect(await jdBox()).toHaveValue(sampleJd));
  expect(starts(t.requests)).toHaveLength(0);
});

it('says why a file was refused', async () => {
  const t = await renderApp('/new', { as: 'happy' });
  await jdBox();
  await t.user.upload(screen.getByLabelText('Upload a file'), new File(['x'], 'locked.pdf', { type: 'application/pdf' }));
  await waitFor(async () => expect(await jdBox()).toHaveAccessibleDescription(/This file is locked/));
});

it('updates the price with each option and sends the choices', async () => {
  const t = await renderApp('/new', { as: 'happy' });
  await walkTo(t.user, 'price');
  const button = await startButton();
  expect(button).toHaveTextContent('8 credits');
  await t.user.click(screen.getByLabelText(/Cover letter/));
  await waitFor(() => expect(button).toHaveTextContent('10 credits'));
  await t.user.click(screen.getByLabelText(/Deep tailoring/));
  await waitFor(() => expect(button).toHaveTextContent('13 credits'));
  await t.user.click(button);
  await waitFor(() => expect(t.router.state.location.pathname).toMatch(/^\/sessions\//));
  expect(t.startBodies.at(-1)).toMatchObject({ cover_letter: true, cover_letter_tone: 'formal', deep_tailoring: true, quoted_price: 13 });
});

it('sends one request for a double click, with a key made from the form', async () => {
  const t = await renderApp('/new', { as: 'happy', stepMs: 50 });
  await walkTo(t.user, 'price');
  await t.user.dblClick(await startButton());
  await waitFor(() => expect(t.router.state.location.pathname).toMatch(/sessions/));
  expect(starts(t.requests)).toHaveLength(1);
  expect(t.startKeys[0]).toMatch(/^[0-9a-f]{64}$/);
  expect(JSON.stringify(localStorage)).not.toContain('Relationship Manager for SME');
});

it('keeps one key when another tab starts first', async () => {
  const t = await renderApp('/new', { as: 'happy' });
  await walkTo(t.user, 'price');
  const button = await startButton();
  // The other tab's run lands before this one is pressed.
  await t.services.api.startSession({ job_description: sampleJd }, 'other-tab');
  await t.user.click(button);
  await waitFor(() => expect(starts(t.requests)).toHaveLength(2));
  const userId = (await t.services.supabase.auth.getSession()).data.session!.user.id;
  expect(t.startKeys[1]).toBe(await startKey(userId, t.startBodies[1]!, null));
});

it('never starts without enough credits and offers what fits', async () => {
  const t = await renderApp('/new', { as: 'insufficient' });
  await walkTo(t.user, 'price');
  const button = await startButton();
  expect(await screen.findByRole('alert')).toHaveTextContent('You need 5 more credits');
  expect(button).toBeDisabled();
  expect(screen.getByRole('button', { name: /Buy credits/ })).toBeDisabled();
  expect(starts(t.requests)).toHaveLength(0);
});

it('keeps the form when going back', async () => {
  const t = await renderApp('/new', { as: 'happy' });
  await walkTo(t.user, 'price');
  await t.user.click(screen.getByLabelText(/Cover letter/));
  await t.user.click(screen.getByRole('button', { name: 'Back' }));
  await step('Look');
  await next(t.user);
  expect(await screen.findByLabelText(/Cover letter/)).toBeChecked();
  await act(() => t.router.navigate('/history'));
  await act(() => t.router.navigate('/new'));
  expect(await jdBox()).toHaveValue(sampleJd);
});

it('goes through the whole wizard by keyboard', async () => {
  const t = await renderApp('/new', { as: 'happy' });
  (await jdBox()).focus();
  await t.user.paste(sampleJd);
  for (const name of ['Your CV', 'Look', 'Price']) {
    screen.getByRole('button', { name: 'Next' }).focus();
    await t.user.keyboard('{Enter}');
    await waitFor(async () => expect(await step(name)).toHaveFocus());
    if (name !== 'Price') await waitFor(() => expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled());
  }
  (await startButton()).focus();
  await t.user.keyboard('{Enter}');
  await waitFor(() => expect(t.router.state.location.pathname).toMatch(/sessions/));
});

it('sends a person with no profile to fill one in', async () => {
  const t = await renderApp('/new', { as: 'new' });
  await walkTo(t.user, 'source');
  expect(await screen.findByRole('link', { name: 'Add your profile' })).toHaveAttribute('href', '/profile');
  expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
});
