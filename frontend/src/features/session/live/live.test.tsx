import { act, screen, waitFor, within } from '@testing-library/react';
import type { UserEvent } from '@testing-library/user-event';
import { renderApp } from '../../../test/renderApp';
import { startButton, walkTo } from '../../wizard/steps';

type Options = Parameters<typeof renderApp>[1];

async function start(as: string, options: Options = {}) {
  const t = await renderApp('/new', { as, stepMs: 20, ...options });
  await walkTo(t.user, 'price');
  await t.user.click(await startButton());
  await waitFor(() => expect(t.router.state.location.pathname).toMatch(/sessions/));
  return t;
}
const answer = () => screen.findByLabelText(/loan portfolio/, {}, { timeout: 6000 });
const stopSheet = async (user: UserEvent) => {
  await user.click(await screen.findByRole('button', { name: 'Stop' }, { timeout: 6000 }));
  return screen.findByRole('dialog');
};
const run = (t: Awaited<ReturnType<typeof start>>, as: string) => t.server.userFor(`${as}@example.test`).sessions[0]!;

it('shows the refund the server quotes, stops once and shows what came back', async () => {
  const t = await start('stop');
  await answer();
  const sheet = await stopSheet(t.user);
  await waitFor(() => expect(sheet).toHaveTextContent('Stop now and get 6 of 8 credits back.'));
  await t.user.dblClick(within(sheet).getByRole('button', { name: 'Stop and get 6 back' }));
  expect(await screen.findByText('6 credits returned.', {}, { timeout: 6000 })).toBeInTheDocument();
  expect(t.requests.filter((r) => r.endsWith('/cancel'))).toHaveLength(1);

  const where = t.router.state.location.pathname;
  await act(() => t.router.navigate('/history'));
  await act(() => t.router.navigate(where));
  expect(await screen.findAllByText('6 credits returned.')).toHaveLength(1);
}, 20000);

it('gives no number when the quote cannot be read', async () => {
  const t = await start('stop', { offlineApi: (p) => /^\/jobs\/[^/]+$/.test(p) });
  await answer();
  const sheet = await stopSheet(t.user);
  await waitFor(() => expect(sheet).toHaveTextContent('returned by the refund rules'));
  expect(within(sheet).getByRole('button', { name: 'Stop this CV' })).toBeEnabled();
}, 20000);

it('says so when the CV finished before the stop', async () => {
  const t = await start('late');
  await answer();
  const sheet = await stopSheet(t.user);
  await t.user.click(await within(sheet).findByRole('button', { name: /Stop and get/ }));
  expect(await screen.findByText(/finished before the stop/, {}, { timeout: 6000 })).toBeInTheDocument();
}, 20000);

it('sends answers typed before the live event with the server’s ids', async () => {
  const never = new Promise<void>(() => {});
  const t = await start('questions', { delayApi: (p) => (p.endsWith('/events') ? never : undefined) });
  await t.user.type(await answer(), 'About 20 crore');
  expect(screen.getByText(/of 1,000/)).toBeInTheDocument();
  expect(screen.getByText(/Expires in 24 hours/)).toBeInTheDocument();
  await t.user.click(screen.getByRole('button', { name: 'Send answers' }));
  await waitFor(() => expect(run(t, 'questions').reply).toEqual({ answers: { q1: 'About 20 crore' } }));
}, 20000);

it('sends blank and skipped answers as a skip', async () => {
  const t = await start('questions');
  await t.user.type(await answer(), '   ');
  await t.user.click(screen.getByRole('button', { name: 'Send answers' }));
  await waitFor(() => expect(run(t, 'questions').reply).toEqual({ skipped: true }));
}, 20000);

it('can skip one question and undo it', async () => {
  const t = await start('questions');
  const box = await answer();
  await t.user.click(screen.getByRole('button', { name: 'Skip' }));
  expect(box).toBeDisabled();
  await t.user.click(screen.getByRole('button', { name: 'Answer this' }));
  expect(box).toBeEnabled();
}, 20000);

it('shows the run as expired, with the refund, when the reply is too late', async () => {
  const t = await start('lapses');
  await t.user.type(await answer(), 'Too late');
  await t.user.click(screen.getByRole('button', { name: 'Send answers' }));
  expect(await screen.findByRole('heading', { name: 'This CV expired' })).toBeInTheDocument();
  expect(screen.getByText('6 credits returned.')).toBeInTheDocument();
}, 20000);

it('lists the steps and says it is still working after a quiet spell', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  await start('happy', { stepMs: 200_000 });
  const steps = await screen.findByRole('list', { name: 'Steps' });
  expect(within(steps).getAllByRole('listitem')).toHaveLength(5);
  expect(screen.queryByText(/still working/i)).not.toBeInTheDocument();
  await act(() => vi.advanceTimersByTimeAsync(46_000));
  expect(await screen.findByText(/still working/i)).toBeInTheDocument();
}, 20000);
