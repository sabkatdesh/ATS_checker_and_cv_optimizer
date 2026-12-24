import { act, screen, waitFor, within } from '@testing-library/react';
import { renderApp } from '../../test/renderApp';

const rows = () => screen.getAllByRole('button', { expanded: false });

it('shows title, company and what is left to check', async () => {
  await renderApp('/history', { as: 'past' });
  const row = await screen.findByRole('button', { name: /Role 25/ }, { timeout: 6000 });
  expect(row).toHaveTextContent('Padma Bank');
  expect(row).toHaveTextContent('1 item to check');
  expect(row.querySelector('img')).toBeInTheDocument();
});

it('loads more without changing the order', async () => {
  const t = await renderApp('/history', { as: 'past' });
  await screen.findByRole('button', { name: /Role 25/ }, { timeout: 6000 });
  expect(rows()).toHaveLength(20);
  await t.user.click(screen.getByRole('button', { name: 'Load more' }));
  await waitFor(() => expect(rows()).toHaveLength(25));
  expect(rows()[0]).toHaveTextContent('Role 25');
  expect(rows()[24]).toHaveTextContent('Role 1');
  expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument();
}, 15000);

it('downloads with a link asked for at that moment', async () => {
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  const t = await renderApp('/history', { as: 'past' });
  await t.user.click(await screen.findByRole('button', { name: /Role 24/ }, { timeout: 6000 }));
  await t.user.click(screen.getByRole('button', { name: 'Download CV' }));
  await waitFor(() => expect(click).toHaveBeenCalled());
  expect(t.requests).toContain('GET /sessions/past-24/download');
  click.mockRestore();
});

it('shows on Home how long a waiting CV has left', async () => {
  const t = await renderApp('/', { as: 'waiting' });
  expect(await screen.findByText('Waiting for your answers (24 h left)', {}, { timeout: 6000 })).toBeInTheDocument();
  await act(() => t.router.navigate('/history'));
  const row = await screen.findByRole('button', { name: /Needs your answer/ });
  expect(within(row).getByText('Needs your answer')).toBeInTheDocument();
});

it('says on Home when the latest CV is ready', async () => {
  await renderApp('/', { as: 'past' });
  expect(await screen.findByText('Your CV is ready', {}, { timeout: 6000 })).toBeInTheDocument();
});
