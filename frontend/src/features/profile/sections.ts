import type { SectionName } from './profileForm';

export interface FieldDef {
  key: string;
  kind?: 'lines' | 'list';
  /** A name the old form used; shown if the current key is empty. */
  legacy?: string;
}

export const SECTIONS: Record<SectionName, { required: string[]; fields: FieldDef[] }> = {
  experience: {
    required: ['job_title', 'company'],
    fields: [{ key: 'job_title' }, { key: 'company' }, { key: 'start_date' }, { key: 'end_date' }, { key: 'responsibilities', kind: 'lines' }, { key: 'achievements', kind: 'lines' }],
  },
  education: { required: ['degree', 'institution'], fields: [{ key: 'degree' }, { key: 'field_of_study' }, { key: 'institution' }, { key: 'graduation_year' }] },
  certifications: { required: ['name'], fields: [{ key: 'name' }, { key: 'issuer' }, { key: 'year' }] },
  projects: { required: ['title'], fields: [{ key: 'title' }, { key: 'description', kind: 'lines' }, { key: 'technologies', kind: 'list' }] },
  licenses: {
    required: ['name'],
    fields: [{ key: 'name' }, { key: 'issuing_body', legacy: 'authority' }, { key: 'license_number', legacy: 'number' }, { key: 'valid_until', legacy: 'expiry' }],
  },
  clinical_practice: { required: ['setting'], fields: [{ key: 'setting' }, { key: 'role' }, { key: 'institution' }, { key: 'responsibilities', kind: 'lines' }] },
  trade_qualifications: { required: ['qualification'], fields: [{ key: 'qualification' }, { key: 'certifying_body' }, { key: 'year' }] },
  publications: { required: ['title'], fields: [{ key: 'title' }, { key: 'authors' }, { key: 'journal_or_venue', legacy: 'journal' }, { key: 'year' }] },
  awards: { required: ['title'], fields: [{ key: 'title' }, { key: 'issuer' }, { key: 'year' }] },
};

const ALWAYS: SectionName[] = ['experience', 'education', 'certifications'];
const BY_DOMAIN: Record<string, SectionName[]> = {
  medical: ['licenses', 'clinical_practice'],
  education: ['publications', 'awards'],
  trades: ['licenses', 'trade_qualifications'],
  legal: ['licenses'],
  creative: ['awards'],
  finance: ['awards'],
  tech: ['projects'],
};

/** A section with saved entries is always shown, whatever the field of work. */
export const visibleSections = (domain: string, filled: (s: SectionName) => boolean): SectionName[] => {
  const wanted = [...ALWAYS, ...(BY_DOMAIN[domain] ?? [])];
  const rest = (Object.keys(SECTIONS) as SectionName[]).filter((s) => !wanted.includes(s) && filled(s));
  return [...wanted, ...rest];
};
