import { screen, waitFor } from '@testing-library/react';
import { renderApp } from '../../test/renderApp';

const slow = { timeout: 6000 };

it('asks someone who has not accepted the terms, once', async () => {
  const t = await renderApp('/history', { as: 'newterms' });
  const box = await screen.findByRole('checkbox', { name: /18 or older/ }, slow);
  const agree = screen.getByRole('button', { name: 'Continue' });
  expect(agree).toBeDisabled();
  await t.user.click(box);
  await t.user.click(agree);
  await waitFor(() => expect(screen.queryByRole('checkbox', { name: /18 or older/ })).not.toBeInTheDocument());
  expect(t.requests).toContain('POST /account/accept-terms');
});

it('deletes only after a confirmation, then offers to keep the account', async () => {
  const t = await renderApp('/settings', { as: 'past' });
  await t.user.click(await screen.findByRole('button', { name: 'Delete my account' }, slow));
  expect(t.requests).not.toContain('POST /account/delete');
  await t.user.click(screen.getByRole('button', { name: 'Delete in 7 days' }));
  const keep = await screen.findByRole('button', { name: 'Keep my account' }, slow);
  expect(screen.getByRole('status', { name: 'Account deletion' })).toHaveTextContent('will be deleted on');
  await t.user.click(keep);
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Keep my account' })).not.toBeInTheDocument());
});

it('asks to sign in again when the sign-in is old', async () => {
  const t = await renderApp('/settings', { as: 'staleauth' });
  await t.user.click(await screen.findByRole('button', { name: 'Delete my account' }, slow));
  await t.user.click(screen.getByRole('button', { name: 'Delete in 7 days' }));
  expect(await screen.findByRole('button', { name: 'Sign out and sign in again' })).toBeInTheDocument();
});

it('gives a download link for the data', async () => {
  const t = await renderApp('/settings', { as: 'past' });
  await t.user.click(await screen.findByRole('button', { name: 'Prepare my data' }, slow));
  expect(await screen.findByRole('link', { name: 'Download the zip file' })).toHaveAttribute('href', expect.stringContaining('cv-data.zip'));
});
