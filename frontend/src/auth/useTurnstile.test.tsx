import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Captcha } from './Captcha';
import { useTurnstile } from './useTurnstile';

function Form() {
  const { attach, failed, retry } = useTurnstile();
  return <Captcha attach={attach} failed={failed} retry={retry} />;
}

const scripts = () => document.querySelectorAll('script[src*="turnstile"]');

afterEach(() => {
  vi.unstubAllEnvs();
  scripts().forEach((s) => s.remove());
});

it('says so when the security check cannot load, and tries again', async () => {
  vi.stubEnv('VITE_TURNSTILE_SITE_KEY', 'site-key');
  render(<Form />);
  const first = scripts()[0]!;
  act(() => void fireEvent.error(first));
  expect(screen.getByRole('alert')).toHaveTextContent('security check could not load');
  await userEvent.setup().click(screen.getByRole('button', { name: 'Try again' }));
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  expect(scripts()).toHaveLength(1);
  expect(scripts()[0]).not.toBe(first);
});
