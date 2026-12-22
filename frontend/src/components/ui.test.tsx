import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Button } from './ui/button';
import { Dialog } from './ui/dialog';
import { Field } from './ui/field';
import { Input } from './ui/input';
import { Logo } from './Logo';
import { UserText, hasBengali } from './UserText';

it('detects Bengali and leaves joiners intact', () => {
  expect(hasBengali('ক্ষমতা উন্নয়ন')).toBe(true);
  expect(hasBengali('Officer')).toBe(false);
  const text = 'র‍্যাব Officer‌ক';
  render(<UserText>{text}</UserText>);
  const node = screen.getByText(/Officer/);
  expect(node.textContent).toBe(text);
  expect(node).toHaveClass('font-bn', 'wrap-anywhere');
});

it('shows the mark alone by default and the full name only when asked', () => {
  const { rerender } = render(<Logo />);
  expect(screen.getByRole('img', { name: 'CV Optimizer' }).textContent).toBe('');
  expect(screen.queryByText('CV Optimizer')).not.toBeInTheDocument();
  rerender(<Logo withName />);
  expect(screen.getByText('CV Optimizer')).toBeInTheDocument();
});

it('blocks a second click while loading and keeps its label', async () => {
  const onClick = vi.fn();
  render(<Button loading onClick={onClick}>Save</Button>);
  const button = screen.getByRole('button', { name: 'Save' });
  await userEvent.click(button);
  expect(button).toHaveAttribute('aria-busy', 'true');
  expect(onClick).not.toHaveBeenCalled();
});

it('ties a field to its label, hint and error', () => {
  render(
    <Field label="Email" hint="Work or personal" error="Enter your email">
      {(props) => <Input {...props} />}
    </Field>,
  );
  const input = screen.getByRole('textbox', { name: 'Email' });
  expect(input).toHaveAttribute('aria-invalid', 'true');
  expect(input).toHaveAccessibleDescription('Work or personal Enter your email');
});

it('names a dialog and closes it with Escape', async () => {
  const onOpenChange = vi.fn();
  render(
    <Dialog open onOpenChange={onOpenChange} title="Stop this run?" closeLabel="Close">
      <p>Body</p>
    </Dialog>,
  );
  expect(screen.getByRole('dialog', { name: 'Stop this run?' })).toBeInTheDocument();
  await userEvent.keyboard('{Escape}');
  expect(onOpenChange).toHaveBeenCalledWith(false);
});
