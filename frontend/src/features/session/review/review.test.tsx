import { act, screen, waitFor, within } from '@testing-library/react';
import { renderApp } from '../../../test/renderApp';
import { startButton, walkTo } from '../../wizard/steps';

async function changes(as = 'happy', options: Parameters<typeof renderApp>[1] = {}) {
  const t = await renderApp('/new', { as, ...options });
  await walkTo(t.user, 'price');
  await t.user.click(await startButton());
  await t.user.click(await screen.findByRole('tab', { name: /Changes/ }, { timeout: 6000 }));
  return t;
}
const row = (text: string) => screen.getByText((_, el) => el?.tagName === 'ARTICLE' && !!el.textContent?.includes(text));
const patches = (requests: string[]) => requests.filter((r) => r.startsWith('PATCH'));
const review = (t: Awaited<ReturnType<typeof changes>>) => t.server.userFor('happy@example.test').sessions[0]!.review!;

it('shows changed lines only until asked for every line', async () => {
  const t = await changes();
  expect(screen.queryByText('Completed KYC checks')).not.toBeInTheDocument();
  await t.user.click(screen.getByRole('button', { name: 'Show every line' }));
  expect(screen.getByText('Completed KYC checks')).toBeInTheDocument();
}, 15000);

it('saves fast decisions as one request and keeps them', async () => {
  const t = await changes();
  await t.user.click(within(row('Managed a portfolio')).getByRole('button', { name: 'Use original' }));
  await t.user.click(within(row('Cut processing')).getByRole('button', { name: 'Leave it out' }));
  await waitFor(() => expect(screen.getByText('All changes saved')).toBeInTheDocument(), { timeout: 4000 });
  expect(patches(t.requests)).toHaveLength(1);
  expect(review(t).lines).toEqual({ 'l-changed': { decision: 'rejected' }, 'l-added': { decision: 'rejected' } });

  const where = t.router.state.location.pathname;
  await act(() => t.router.navigate('/history'));
  await act(() => t.router.navigate(where));
  await t.user.click(await screen.findByRole('tab', { name: /Changes/ }));
  expect(within(row('Managed a portfolio')).getByRole('button', { name: 'Use original' })).toHaveAttribute('aria-pressed', 'true');
}, 20000);

it('undoes back to the AI text', async () => {
  const t = await changes();
  const line = row('Managed a portfolio');
  await t.user.click(within(line).getByRole('button', { name: 'Use original' }));
  await waitFor(() => expect(review(t).lines['l-changed']).toBeTruthy(), { timeout: 4000 });
  await t.user.click(within(line).getByRole('button', { name: 'Keep change' }));
  await waitFor(() => expect(review(t).lines).toEqual({}), { timeout: 4000 });
}, 20000);

it('edits in place with the keyboard and returns focus', async () => {
  const t = await changes();
  const edit = within(row('Managed a portfolio')).getByRole('button', { name: 'Edit' });
  edit.focus();
  await t.user.keyboard('{Enter}');
  const box = screen.getByLabelText('Your wording');
  expect(box).toHaveFocus();
  await t.user.keyboard('{Escape}');
  expect(screen.queryByLabelText('Your wording')).not.toBeInTheDocument();
  expect(within(row('Managed a portfolio')).getByRole('button', { name: 'Edit' })).toHaveFocus();
  await t.user.keyboard('{Enter}');
  await t.user.clear(screen.getByLabelText('Your wording'));
  await t.user.type(screen.getByLabelText('Your wording'), 'Ran the SME book{Enter}');
  await waitFor(() => expect(review(t).lines['l-changed']).toEqual({ decision: 'edited', text: 'Ran the SME book' }), { timeout: 4000 });
  expect(screen.getByText('From you')).toBeInTheDocument();
}, 20000);

it('keeps the decision and says so when another tab changed the CV', async () => {
  const t = await changes();
  t.server.userFor('happy@example.test').sessions[0]!.review!.rev = 7;
  await t.user.click(within(row('Managed a portfolio')).getByRole('button', { name: 'Use original' }));
  expect(await screen.findByRole('alert', {}, { timeout: 4000 })).toHaveTextContent('changed in another tab');
  expect(within(row('Managed a portfolio')).getByRole('button', { name: 'Use original' })).toHaveAttribute('aria-pressed', 'true');
  await t.user.click(screen.getByRole('button', { name: 'Try again' }));
  await waitFor(() => expect(review(t).lines['l-changed']).toEqual({ decision: 'rejected' }), { timeout: 4000 });
}, 20000);

it('asks before leaving with typed text', async () => {
  const t = await changes();
  await t.user.click(within(row('Managed a portfolio')).getByRole('button', { name: 'Edit' }));
  await t.user.type(screen.getByLabelText('Your wording'), ' more');
  await act(() => t.router.navigate('/history'));
  expect(await screen.findByRole('dialog', { name: 'Leave without saving?' })).toBeInTheDocument();
}, 20000);

it('goes from a flagged claim to its editor', async () => {
  const t = await renderApp('/new', { as: 'unsupported' });
  await walkTo(t.user, 'price');
  await t.user.click(await startButton());
  const card = await screen.findByRole('article', { name: 'Check this' }, { timeout: 6000 });
  await t.user.click(within(card).getByRole('button', { name: 'Edit' }));
  expect(await screen.findByLabelText('Your wording')).toHaveValue('Cut processing costs by 40%');
}, 20000);
