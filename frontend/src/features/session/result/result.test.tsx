import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { loadNamespace } from '../../../i18n/lazy';
import { ScoreDelta } from './ScoreDelta';
import { renderApp } from '../../../test/renderApp';
import { startButton, walkTo } from '../../wizard/steps';

async function finished(as: string) {
  const t = await renderApp('/new', { as });
  await walkTo(t.user, 'price');
  await t.user.click(await startButton());
  await screen.findByRole('tab', { name: 'Preview' }, { timeout: 6000 });
  return t;
}
const download = () => screen.findByRole('button', { name: /Download CV|Check \d item/ });
const claimCard = async () => screen.findByRole('article', { name: 'Check this' });

it('shows the score before and after with what is missing', async () => {
  await finished('happy');
  expect(await screen.findByText('81')).toBeInTheDocument();
  expect(screen.getByText(/up from 58/)).toBeInTheDocument();
  expect(screen.getByText('credit appraisal')).toBeInTheDocument();
}, 15000);

it('downloads through a fresh link each time', async () => {
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  const t = await finished('happy');
  await t.user.click(await download());
  await waitFor(() => expect(click).toHaveBeenCalledTimes(1));
  await t.user.click(await download());
  await waitFor(() => expect(click).toHaveBeenCalledTimes(2));
  expect(t.requests.filter((r) => r.endsWith('/download'))).toHaveLength(2);
  click.mockRestore();
}, 15000);

it('locks the download until a flagged claim is decided, and jumps to it', async () => {
  const t = await finished('unsupported');
  const button = await download();
  await waitFor(() => expect(button).toHaveTextContent('Check 1 item first'));
  const card = await claimCard();
  expect(card).toHaveTextContent('Cut processing costs by 40%');
  expect(card).toHaveTextContent('Check this');
  await t.user.click(button);
  expect(card).toHaveFocus();
  expect(t.requests.filter((r) => r.endsWith('/download'))).toHaveLength(0);

  await t.user.click(within(card).getByRole('button', { name: 'Keep, it’s true' }));
  await waitFor(() => expect(screen.getByRole('button', { name: 'Download CV' })).toBeInTheDocument());
  expect(screen.getByText('You confirmed this')).toBeInTheDocument();
}, 20000);

it('removes a claim’s line', async () => {
  const t = await finished('unsupported');
  await t.user.click(within(await claimCard()).getByRole('button', { name: 'Remove' }));
  await waitFor(() => expect(screen.getByRole('button', { name: 'Download CV' })).toBeInTheDocument());
  const run = t.server.userFor('unsupported@example.test').sessions[0]!;
  expect(run.review).toMatchObject({ claims: { c1: 'removed' } });
}, 20000);

it('gives no score for a job it does not score', async () => {
  await finished('nurse');
  expect(await screen.findByText(/don’t score this type of job/)).toBeInTheDocument();
}, 15000);

it('says when it was made with Classic instead', async () => {
  await finished('fallback');
  expect(await screen.findByText('Made with Classic instead.')).toBeInTheDocument();
}, 15000);

it('advises on a long CV and reloads an expired page image once', async () => {
  const t = await finished('long');
  expect(await screen.findByText(/This CV runs to 4 pages/)).toBeInTheDocument();
  const previews = () => t.requests.filter((r) => r.endsWith('/preview')).length;
  const before = previews();
  const image = screen.getByAltText('CV preview page 1 of 4');
  fireEvent.error(image);
  await waitFor(() => expect(previews()).toBe(before + 1));
  fireEvent.error(screen.getByAltText('CV preview page 1 of 4'));
  await act(() => new Promise((done) => setTimeout(done, 50)));
  expect(previews()).toBe(before + 1);
}, 20000);

it('says what was found and why in plain words, not internal codes', async () => {
  await finished('unsupported');
  const card = await claimCard();
  expect(card).toHaveTextContent('“Cut processing costs by 40%”');
  expect(card).toHaveTextContent('This number is not in your CV or answers.');
  expect(card).not.toHaveTextContent(/number_not_in_source|40 in:/);
}, 15000);

it.each([
  [58, 81, 'of 100, up from 58'],
  [81, 81, 'of 100, the same as before'],
  [90, 81, 'of 100, down from 90'],
])('words a score that moved from %i to %i', async (before, current, words) => {
  await loadNamespace('result');
  render(<ScoreDelta score={{ applies: true, before, after: current, current, breakdown: {}, missing: [] }} />);
  expect(screen.getByText(words)).toBeInTheDocument();
});


async function decideThenPreview(options: Parameters<typeof renderApp>[1]) {
  const t = await renderApp('/new', { as: 'happy', ...options });
  await walkTo(t.user, 'price');
  await t.user.click(await startButton());
  await t.user.click(await screen.findByRole('tab', { name: /Changes/ }, { timeout: 6000 }));
  await t.user.click(screen.getAllByRole('button', { name: 'Use original' })[0]!);
  await t.user.click(screen.getByRole('tab', { name: 'Preview' }));
  return t;
}

it('does not hand out a file while a decision is still being saved', async () => {
  let release = () => {};
  const held = new Promise<void>((done) => (release = done));
  await decideThenPreview({ delayApi: (path) => (path.endsWith('/review') ? held : undefined) });
  expect(await download()).toBeDisabled();
  expect(screen.getByText('Saving your changes…')).toBeInTheDocument();
  release();
  await waitFor(async () => expect(await download()).toBeEnabled(), { timeout: 4000 });
}, 20000);

it('says so when a decision could not be saved, and lets it be sent again', async () => {
  let offline = true;
  const t = await decideThenPreview({ offlineApi: (path) => offline && path.endsWith('/review') });
  expect(await screen.findByText(/Your changes aren’t saved yet/, {}, { timeout: 4000 })).toBeInTheDocument();
  expect(await download()).toBeDisabled();
  offline = false;
  await t.user.click(screen.getByRole('button', { name: 'Try again' }));
  await waitFor(async () => expect(await download()).toBeEnabled(), { timeout: 4000 });
}, 20000);
