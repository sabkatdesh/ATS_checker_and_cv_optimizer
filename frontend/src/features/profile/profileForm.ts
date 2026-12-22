import type { Profile } from '../../api/contract';

export const BASICS = ['full_name', 'email', 'phone', 'location', 'linkedin', 'github', 'portfolio', 'summary'] as const;
export const SKILLS = ['hard_skills', 'tools', 'frameworks', 'cloud_platforms', 'soft_skills'] as const;

export type Entry = Record<string, unknown>;
export type SectionName =
  | 'experience' | 'education' | 'certifications' | 'projects' | 'licenses'
  | 'clinical_practice' | 'trade_qualifications' | 'publications' | 'awards';

export const SECTION_NAMES: SectionName[] = [
  'experience', 'education', 'certifications', 'projects', 'licenses',
  'clinical_practice', 'trade_qualifications', 'publications', 'awards',
];

export interface ProfileForm {
  basics: Record<(typeof BASICS)[number], string>;
  domain: string;
  skills: Record<(typeof SKILLS)[number], string>;
  entries: Record<SectionName, Entry[]>;
}

const asList = (value: unknown) => (Array.isArray(value) ? value.map(String) : typeof value === 'string' ? [value] : []);
const skillsOf = (p: Profile) => (p.skills ?? {}) as Record<string, unknown>;
const entriesOf = (p: Profile, name: SectionName) => ((p as Record<string, unknown>)[name] ?? []) as Entry[];

export function toForm(p: Profile): ProfileForm {
  return {
    basics: Object.fromEntries(BASICS.map((k) => [k, p[k] ?? ''])) as ProfileForm['basics'],
    domain: p.domain ?? 'general',
    skills: Object.fromEntries(SKILLS.map((k) => [k, asList(skillsOf(p)[k]).join(', ')])) as ProfileForm['skills'],
    entries: Object.fromEntries(SECTION_NAMES.map((k) => [k, entriesOf(p, k)])) as ProfileForm['entries'],
  };
}

/** Writes back only what changed, so fields the form never showed survive a save. */
export function fromForm(form: ProfileForm, base: Profile): Profile {
  const before = toForm(base);
  const out: Record<string, unknown> = { ...base };
  for (const key of BASICS) if (form.basics[key] !== before.basics[key]) out[key] = form.basics[key];
  if (form.domain !== before.domain) out.domain = form.domain;
  const changed = SKILLS.filter((k) => form.skills[k] !== before.skills[k]);
  if (changed.length) {
    const skills = { ...skillsOf(base) };
    for (const k of changed) skills[k] = form.skills[k].split(',').map((s) => s.trim()).filter(Boolean);
    out.skills = skills;
  }
  for (const name of SECTION_NAMES) {
    const original = (base as Record<string, unknown>)[name];
    const untouched = original === form.entries[name] || (original == null && form.entries[name].length === 0);
    if (!untouched) out[name] = form.entries[name];
  }
  return out as Profile;
}
