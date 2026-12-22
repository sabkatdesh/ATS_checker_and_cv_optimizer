import { screen, within } from '@testing-library/react';
import { profile as schema } from '../../api/contract';
import { bengaliProfile, sampleProfile } from '../../mocks/fixtures';
import { renderApp } from '../../test/renderApp';
import { fromForm, toForm } from './profileForm';

const base = schema.parse(sampleProfile);
const cases = {
  banker: sampleProfile,
  bengali: bengaliProfile,
  nurse: { ...sampleProfile, domain: 'medical', licenses: [{ name: 'RN', authority: 'BNMC', number: '1', expiry: '2028' }], clinical_practice: [{ ward: 'ICU' }] },
  trades: { ...sampleProfile, domain: 'trades', trade_qualifications: [{ name: 'Electrical', level: '2' }] },
  academic: { ...sampleProfile, domain: 'education', publications: [{ title: 'Paper', year: '2024' }], awards: [{ title: 'Prize' }] },
  fresh: { ...sampleProfile, experience: [] },
  mixed: { ...sampleProfile, full_name: 'Rahim রহিম', languages: [{ language: 'বাংলা' }], volunteering: [{ role: 'Tutor' }], references_available: true },
  stringLists: { ...sampleProfile, experience: [{ ...sampleProfile.experience[0], responsibilities: 'One line\nTwo' }] },
};

it.each(Object.entries(cases))('round-trips the %s profile without losing anything', (_, value) => {
  const parsed = schema.parse(value);
  expect(fromForm(toForm(parsed), parsed)).toEqual(parsed);
});

it('turns typed skill text into a list', () => {
  const form = toForm(base);
  form.skills.tools = ' Excel, SAP ,, ';
  expect((fromForm(form, base).skills as { tools: string[] }).tools).toEqual(['Excel', 'SAP']);
});

it('never shows a form that could overwrite the profile when loading failed', async () => {
  await renderApp('/profile', { as: 'broken' });
  await screen.findByRole('button', { name: 'Try again' }, { timeout: 8000 });
  expect(screen.queryByRole('button', { name: 'Save profile' })).not.toBeInTheDocument();
}, 15000);

it('saves edits and keeps unsaved text through a token refresh', async () => {
  const t = await renderApp('/profile', { as: 'happy' });
  const name = await screen.findByLabelText('Full name');
  await t.user.clear(name);
  await t.user.type(name, 'Edited Name');
  await t.services.supabase.auth.refreshSession();
  expect(screen.getByLabelText('Full name')).toHaveValue('Edited Name');
  await t.user.click(screen.getByRole('button', { name: 'Save profile' }));
  expect(await screen.findByText('Profile saved')).toBeInTheDocument();
  expect(t.server.userFor('happy@example.test').profile).toMatchObject({ full_name: 'Edited Name' });
});

it('says what an incomplete entry is missing', async () => {
  const t = await renderApp('/profile', { as: 'happy' });
  const section = await screen.findByRole('group', { name: 'Experience' });
  await t.user.click(within(section).getByRole('button', { name: 'Add' }));
  expect(within(section).getByRole('alert')).toHaveTextContent('Job title and company');
});

it('fills the form from an imported CV without saving it', async () => {
  const t = await renderApp('/profile', { as: 'happy' });
  await t.user.click(await screen.findByRole('button', { name: 'Import a CV' }));
  const dialog = await screen.findByRole('dialog');
  await t.user.click(within(dialog).getByLabelText('CV text'));
  await t.user.paste('Experienced banker. '.repeat(10));
  await t.user.click(within(dialog).getByRole('button', { name: 'Read my CV' }));
  expect(await screen.findByDisplayValue('Imported Person', {}, { timeout: 4000 })).toBeInTheDocument();
  expect(t.requests).not.toContain('POST /profile');
}, 15000);

it('loads the saved profile into the form', async () => {
  await renderApp('/profile', { as: 'happy' });
  expect(await screen.findByLabelText('Full name')).toHaveValue('Nusrat Jahan');
  expect(screen.getByDisplayValue('Example Bank')).toBeInTheDocument();
});
