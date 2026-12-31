import { screen } from '@testing-library/react';
import { renderApp } from '../../test/renderApp';

const slow = { timeout: 6000 };

it.each([
  ['/legal/privacy', 'Privacy Policy'],
  ['/legal/terms', 'Terms of Service'],
  ['/legal/data', 'Your data and cookies'],
])('%s is public and marked as a draft', async (path, heading) => {
  await renderApp(path);
  expect(await screen.findByRole('heading', { level: 1, name: heading }, slow)).toBeInTheDocument();
  expect(screen.getByText('Draft, not legally reviewed')).toBeInTheDocument();
});

it('names every company that handles the data', async () => {
  await renderApp('/legal/privacy');
  const page = await screen.findByRole('main', {}, slow);
  for (const name of ['Supabase', 'Railway', 'Amazon Web Services', 'Cloudflare', 'Resend', 'Sentry', 'Langfuse', 'Google']) {
    expect(page).toHaveTextContent(name);
  }
});

it('is linked from the landing page', async () => {
  await renderApp('/');
  expect(await screen.findByRole('link', { name: 'Privacy' }, slow)).toHaveAttribute('href', '/legal/privacy');
});
