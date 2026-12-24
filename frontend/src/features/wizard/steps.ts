// How the tests walk the wizard, the way a person does.
import { screen, waitFor } from '@testing-library/react';
import type { UserEvent } from '@testing-library/user-event';
import { sampleJd } from '../../mocks/fixtures';

export const jdBox = () => screen.findByLabelText('Job post');
export const next = (user: UserEvent) => user.click(screen.getByRole('button', { name: 'Next' }));
export const step = (name: string) => screen.findByRole('heading', { level: 2, name });

/** Paste the post and stop on the step that was asked for. */
export async function walkTo(user: UserEvent, to: 'source' | 'look' | 'price', jd = sampleJd) {
  await user.click(await jdBox());
  if (jd) await user.paste(jd);
  await next(user);
  await step('Your CV');
  if (to === 'source') return;
  await waitFor(() => expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled());
  await next(user);
  await step('Look');
  if (to === 'look') return;
  await next(user);
  await step('Price');
}

export async function startButton() {
  const button = await screen.findByRole('button', { name: /^Make my CV/ });
  await waitFor(() => expect(button).toHaveTextContent('credits'));
  return button;
}
