import { profile, type Profile } from '../../api/contract';

type Raw = Record<string, unknown>;
const obj = (value: unknown) => (value && typeof value === 'object' ? (value as Raw) : {});
const list = (value: unknown) => (Array.isArray(value) ? value.map(obj) : []);
// A missing value must not be written over what the form already holds.
const found = (value: Raw) => Object.fromEntries(Object.entries(value).filter(([, v]) => v != null && v !== ''));

/** The importer answers in the CV schema; the profile form and the save route use flat names. */
export function fromImport(raw: unknown): Profile {
  const cv = obj(raw);
  const meta = obj(cv.meta);
  const links = obj(meta.optional_links);
  const { professional_summary, work_experience, domain, ...rest } = cv;
  for (const unused of ['meta', 'experience_summary', 'quality_flags']) delete rest[unused];
  return profile.parse(
    found({
      ...rest,
      full_name: meta.full_name,
      email: meta.email,
      phone: meta.phone,
      location: meta.location,
      linkedin: meta.linkedin,
      github: links.GitHub,
      portfolio: links.Portfolio,
      summary: professional_summary,
      // "general" is the importer's fallback, not a choice worth keeping.
      domain: domain === 'general' ? null : domain,
      experience: list(work_experience).map(({ company_name, ...entry }) => found({ ...entry, company: company_name })),
      education: list(cv.education).map(found),
    }),
  );
}
