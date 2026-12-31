import { act, screen, waitFor } from '@testing-library/react';
import { renderApp } from '../../test/renderApp';
import { startButton, walkTo } from '../wizard/steps';

async function letterTab(as = 'happy', options: Parameters<typeof renderApp>[1] = {}) {
  const t = await renderApp('/new', { as, ...options });
  await walkTo(t.user, 'price');
  await t.user.click(await startButton());
  await t.user.click(await screen.findByRole('tab', { name: 'Letter' }, { timeout: 6000 }));
  return t;
}
const write = () => screen.findByRole('button', { name: 'Write the letter' });
const box = () => screen.findByRole('textbox', { name: 'Cover letter' }, { timeout: 4000 });
const orders = (requests: string[]) => requests.filter((r) => r.endsWith('/cover-letter/generate'));
const at = async (t: Awaited<ReturnType<typeof letterTab>>, path: string) => act(() => t.router.navigate(path));

it('shows the price and charges once on a double click', async () => {
  const t = await letterTab();
  expect(await screen.findByText('2 credits')).toBeInTheDocument();
  await t.user.dblClick(await write());
  expect(await box()).toHaveValue('Dear hiring manager,\n\nI am applying for this role.');
  expect(orders(t.requests)).toHaveLength(1);
}, 20000);

it('saves and then downloads the letter', async () => {
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    expect(this.download).toBe('Letter-Padma-Bank.pdf');
  });
  const t = await letterTab();
  await t.user.click(await write());
  await t.user.type(await box(), ' Thank you.');
  await t.user.click(screen.getByRole('button', { name: 'Save letter' }));
  expect(await screen.findByText('Saved. PDF updated.')).toBeInTheDocument();
  await t.user.click(screen.getByRole('button', { name: 'Download letter' }));
  await waitFor(() => expect(click).toHaveBeenCalled());
  expect(await box()).toHaveValue('Dear hiring manager,\n\nI am applying for this role. Thank you.');
  click.mockRestore();
}, 20000);

it('keeps the text when a save fails, across tabs, and asks before leaving', async () => {
  const t = await letterTab('happy', { offlineApi: (p) => p.endsWith('/cover-letter') });
  await t.user.click(await write());
  await t.user.type(await box(), ' More.');
  await t.user.click(screen.getByRole('button', { name: 'Save letter' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('The old PDF is unchanged.');
  await t.user.click(screen.getByRole('tab', { name: 'Preview' }));
  await t.user.click(screen.getByRole('tab', { name: 'Letter' }));
  expect(await box()).toHaveValue('Dear hiring manager,\n\nI am applying for this role. More.');
  await at(t, '/history');
  expect(await screen.findByRole('dialog', { name: 'Leave without saving?' })).toBeInTheDocument();
}, 20000);

it('picks the letter up again after leaving, and returns the credits on Stop', async () => {
  const t = await letterTab('quiet');
  await t.user.click(await write());
  expect(await screen.findByText('Writing your letter')).toBeInTheDocument();
  const where = t.router.state.location.pathname.split('/').pop()!;
  await at(t, '/history');
  await at(t, `/cover-letters/${where}`);
  expect(await screen.findByText('Writing your letter', {}, { timeout: 4000 })).toBeInTheDocument();
  await t.user.click(screen.getByRole('button', { name: 'Stop' }));
  expect(await screen.findByRole('dialog', { name: 'Stop this letter?' })).toBeInTheDocument();
  await t.user.click(await screen.findByRole('button', { name: 'Stop and get 2 back' }));
  expect(await screen.findByText('2 credits returned.', {}, { timeout: 4000 })).toBeInTheDocument();
  expect(await write()).toBeInTheDocument();
  expect(orders(t.requests)).toHaveLength(1);
}, 20000);

it('asks about a statement it cannot confirm before the letter is ready', async () => {
  const t = await letterTab('flagged');
  await t.user.click(await write());
  await box();
  const list = await screen.findByRole('region', { name: 'Check before you download' });
  expect(list).toHaveTextContent('I am applying for this role.');
  await t.user.click(screen.getByRole('button', { name: 'This is true' }));
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Check before you download' })).not.toBeInTheDocument());
  expect(t.requests.some((r) => r.endsWith('/cover-letter/confirm'))).toBe(true);
}, 20000);
