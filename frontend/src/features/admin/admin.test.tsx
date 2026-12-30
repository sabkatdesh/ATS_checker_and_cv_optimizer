import { screen, waitFor } from '@testing-library/react';
import { renderApp } from '../../test/renderApp';

const slow = { timeout: 6000 };

it('shows the spend and pauses new CVs', async () => {
  const t = await renderApp('/admin', { as: 'owner' });
  expect(await screen.findByText('$1.20 of $30', {}, slow)).toBeInTheDocument();
  expect(screen.getByText('tailor')).toBeInTheDocument();
  await t.user.click(screen.getByRole('button', { name: 'Pause new CVs' }));
  expect(await screen.findByRole('button', { name: 'Resume new CVs' }, slow)).toBeInTheDocument();
});

it('approves held bonuses', async () => {
  const t = await renderApp('/admin', { as: 'owner' });
  await t.user.click(await screen.findByRole('button', { name: 'Approve 1' }, slow));
  await waitFor(() => expect(screen.getByText('No bonus is waiting.')).toBeInTheDocument());
  expect(t.requests).toContain('POST /admin/bonuses/approve');
});

it('looks like a wrong address to everyone else', async () => {
  await renderApp('/admin', { as: 'past' });
  expect(await screen.findByRole('heading', { name: /not found/i }, slow)).toBeInTheDocument();
});
