import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import '../../i18n';
import { UpdatePrompt } from './UpdatePrompt';

it('says nothing until a new version is waiting', () => {
  render(<UpdatePrompt ready={false} update={() => {}} />);
  expect(screen.queryByRole('button')).not.toBeInTheDocument();
});

it('updates only when the person asks', async () => {
  const update = vi.fn();
  render(<UpdatePrompt ready update={update} />);
  expect(screen.getByText('A new version is ready.')).toBeInTheDocument();
  expect(update).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole('button', { name: 'Update' }));
  expect(update).toHaveBeenCalledOnce();
});
