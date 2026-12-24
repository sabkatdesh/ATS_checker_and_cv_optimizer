import { screen, within } from '@testing-library/react';
import { profile as schema } from '../../api/contract';
import { sampleProfile } from '../../mocks/fixtures';
import { renderApp } from '../../test/renderApp';
import { fromForm, toForm } from './profileForm';

const extras = {
  headline: 'Banker',
  personal_details: { father: 'Abdul Karim', nationality: 'Bangladeshi' },
  grants: [{ title: 'Survey', funder: 'UGC' }],
  teaching: [],
};
const base = schema.parse({ ...sampleProfile, render_extras: extras });

it('keeps the other details when one field changes, and leaves out a cleared one', () => {
  const form = toForm(base);
  form.extras.personal.father = '';
  form.extras.name_bn = 'রহিম';
  expect(fromForm(form, base).render_extras).toEqual({
    name_bn: 'রহিম',
    headline: 'Banker',
    personal_details: { nationality: 'Bangladeshi' },
    grants: [{ title: 'Survey', funder: 'UGC' }],
    teaching: [],
  });
});

it('does not touch the details when nothing in them changed', () => {
  expect(fromForm(toForm(base), base)).toEqual(base);
});

it('saves the details typed on the profile page', async () => {
  const t = await renderApp('/profile', { as: 'happy' });
  await t.user.type(await screen.findByLabelText('Father’s name'), 'Abdul Karim', {});
  expect(screen.getByText(/never sent to the AI/)).toBeInTheDocument();
  const grants = screen.getByRole('group', { name: 'Grants' });
  await t.user.click(within(grants).getByRole('button', { name: 'Add a grant' }));
  await t.user.type(within(grants).getByLabelText('Grant title'), 'Survey');
  await t.user.click(screen.getByRole('button', { name: 'Save profile' }));
  expect(await screen.findByText('Profile saved')).toBeInTheDocument();
  expect(t.server.userFor('happy@example.test').profile).toMatchObject({
    render_extras: { personal_details: { father: 'Abdul Karim' }, grants: [{ title: 'Survey' }] },
  });
}, 20000);
