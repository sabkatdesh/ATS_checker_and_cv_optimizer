import { render, screen } from '@testing-library/react';
import { StrictMode } from 'react';
import App from '../App.jsx';

it('renders the sign-in form under StrictMode', async () => {
  render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
  expect(await screen.findAllByRole('button', { name: /sign in/i })).not.toHaveLength(0);
});
