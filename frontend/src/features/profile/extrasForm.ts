// Details that are only printed on some templates. The server replaces them as one object,
// so the whole set is always sent, with empty fields left out.
export const PERSONAL = ['dob', 'nationality', 'father', 'mother', 'marital', 'address'] as const;
export const GRANT = ['title', 'funder', 'amount', 'year'] as const;
export const TEACHING = ['course', 'institution', 'term'] as const;

export type Row = Record<string, string>;
export interface ExtrasForm {
  name_bn: string;
  headline: string;
  personal: Row;
  grants: Row[];
  teaching: Row[];
}

const obj = (value: unknown) => (value && typeof value === 'object' ? (value as Record<string, unknown>) : {});
const text = (value: unknown) => (value == null ? '' : String(value));
const pick = (value: unknown, keys: readonly string[]): Row => Object.fromEntries(keys.map((k) => [k, text(obj(value)[k])]));
const rows = (value: unknown, keys: readonly string[]) => (Array.isArray(value) ? value.map((v) => pick(v, keys)) : []);
const filled = (row: Row): Row => Object.fromEntries(Object.entries(row).filter(([, v]) => v.trim()));

export function toExtrasForm(raw: unknown): ExtrasForm {
  const e = obj(raw);
  return {
    name_bn: text(e.name_bn),
    headline: text(e.headline),
    personal: pick(e.personal_details, PERSONAL),
    grants: rows(e.grants, GRANT),
    teaching: rows(e.teaching, TEACHING),
  };
}

export function fromExtrasForm(form: ExtrasForm) {
  const personal = filled(form.personal);
  return {
    ...filled({ name_bn: form.name_bn, headline: form.headline }),
    ...(Object.keys(personal).length ? { personal_details: personal } : {}),
    // A row without its main field cannot be printed.
    grants: form.grants.filter((g) => g.title?.trim()).map(filled),
    teaching: form.teaching.filter((c) => c.course?.trim()).map(filled),
  };
}
