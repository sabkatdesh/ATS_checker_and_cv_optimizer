import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useBlocker } from 'react-router';
import { profile as profileSchema, type Profile } from '../../api/contract';
import { errorText } from '../../api/errors';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';
import { Page } from '../../components/shell/Page';
import { QueryState } from '../../components/state/QueryState';
import { Button } from '../../components/ui/button';
import { Dialog } from '../../components/ui/dialog';
import { Field } from '../../components/ui/field';
import { Checkbox, Input, Select, Textarea } from '../../components/ui/input';
import { Card } from '../../components/ui/misc';
import { CvDefaults } from './CvDefaults';
import { EntrySection } from './EntrySection';
import { ExtrasSection } from './ExtrasSection';
import { ImportDialog } from './ImportDialog';
import { PhotoUploader } from './PhotoUploader';
import { BASICS, fromForm, SECTION_NAMES, SKILLS, toForm, type ProfileForm } from './profileForm';
import { visibleSections } from './sections';

const DOMAINS = ['general', 'tech', 'medical', 'education', 'trades', 'finance', 'legal', 'creative'] as const;

/** Keeps what the person already typed; an import only fills what it found. */
function merge(current: ProfileForm, imported: Profile): ProfileForm {
  const next = toForm(imported);
  return {
    ...current,
    domain: imported.domain ?? current.domain,
    basics: Object.fromEntries(BASICS.map((k) => [k, next.basics[k] || current.basics[k]])) as ProfileForm['basics'],
    skills: Object.fromEntries(SKILLS.map((k) => [k, next.skills[k] || current.skills[k]])) as ProfileForm['skills'],
    entries: Object.fromEntries(SECTION_NAMES.map((k) => [k, next.entries[k].length ? next.entries[k] : current.entries[k]])) as ProfileForm['entries'],
  };
}

function Editor({ initial }: { initial: Profile }) {
  const { t } = useTranslation('profile');
  const { api } = useServices();
  const { userId } = useAuth();
  const queries = useQueryClient();
  // Seeded once: a refetch never overwrites unsaved edits.
  const [base, setBase] = useState(initial);
  const [form, setForm] = useState(() => toForm(initial));
  const [dirty, setDirty] = useState(false);
  const [saved, setSaved] = useState(false);
  const edits = useRef(0);
  const edit = (next: ProfileForm) => {
    edits.current += 1;
    setForm(next);
    setDirty(true);
    setSaved(false);
  };
  const save = useMutation({
    mutationFn: ({ value }: { value: Profile; at: number }) => api.saveProfile(value),
    onSuccess: (_, { value, at }) => {
      setBase(value);
      queries.setQueryData(['profile', userId], value);
      void queries.invalidateQueries({ queryKey: ['preferred-template'] });
      // Typed while the save was on its way: keep it, and keep it marked unsaved.
      if (at !== edits.current) return;
      setForm(toForm(value));
      setDirty(false);
      setSaved(true);
    },
  });
  const blocker = useBlocker(dirty);

  useEffect(() => {
    if (!dirty) return undefined;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  return (
    <>
      <ImportDialog
        onImported={(p) => {
          // Sections the form does not show still have to reach the save.
          const { languages, volunteering } = p as Record<string, unknown[] | undefined>;
          setBase((b) => ({ ...b, ...(languages?.length ? { languages } : {}), ...(volunteering?.length ? { volunteering } : {}) }));
          edit(merge(form, p));
        }}
      />
      <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); if (!save.isPending) save.mutate({ value: fromForm(form, base), at: edits.current }); }}>
        <Card className="flex flex-col gap-4">
          {BASICS.map((key) => (
            <Field key={key} label={t(`fields.${key}`)}>
              {(p) => {
                const set = (value: string) => edit({ ...form, basics: { ...form.basics, [key]: value } });
                return key === 'summary' ? (
                  <Textarea {...p} rows={4} value={form.basics[key]} onChange={(e) => set(e.target.value)} />
                ) : (
                  <Input {...p} type={key === 'email' ? 'email' : 'text'} value={form.basics[key]} onChange={(e) => set(e.target.value)} />
                );
              }}
            </Field>
          ))}
          <Field label={t('fields.domain')}>
            {(p) => (
              <Select {...p} value={form.domain} onChange={(e) => edit({ ...form, domain: e.target.value })}>
                {DOMAINS.map((d) => <option key={d} value={d}>{t(`domains.${d}`)}</option>)}
              </Select>
            )}
          </Field>
          <Checkbox
            label={t('bangla')}
            checked={form.bangla}
            onChange={(e) => edit({ ...form, bangla: e.target.checked })}
          />
        </Card>
        <CvDefaults form={form} onChange={edit} />
        <PhotoUploader />
        <Card className="flex flex-col gap-4">
          <h2 className="m-0 text-lg font-semibold">{t('skills.title')}</h2>
          {SKILLS.map((key) => (
            <Field key={key} label={t(`skills.${key}`)} hint={t('skills.hint')}>
              {(p) => <Input {...p} value={form.skills[key]} onChange={(e) => edit({ ...form, skills: { ...form.skills, [key]: e.target.value } })} />}
            </Field>
          ))}
        </Card>
        {visibleSections(form.domain, (s) => form.entries[s].length > 0).map((name) => (
          <EntrySection key={name} name={name} entries={form.entries[name]} onChange={(next) => edit({ ...form, entries: { ...form.entries, [name]: next } })} />
        ))}
        <ExtrasSection value={form.extras} onChange={(extras) => edit({ ...form, extras })} />
        {save.isError && <p role="alert" className="m-0 font-semibold text-danger">{errorText(save.error)}</p>}
        <p role="status" className="m-0 font-semibold">{saved && t('saved')}</p>
        <Button type="submit" size="lg" loading={save.isPending}>{t('save')}</Button>
      </form>
      <Dialog open={blocker.state === 'blocked'} onOpenChange={() => blocker.reset?.()} title={t('leave.title')} description={t('leave.body')}>
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="secondary" onClick={() => blocker.reset?.()}>{t('leave.stay')}</Button>
          <Button variant="destructive" onClick={() => blocker.proceed?.()}>{t('leave.go')}</Button>
        </div>
      </Dialog>
    </>
  );
}

export function Component() {
  const { t } = useTranslation('profile');
  const { api } = useServices();
  const { userId } = useAuth();
  const query = useQuery({
    queryKey: ['profile', userId],
    queryFn: async () => (await api.getProfile()) ?? profileSchema.parse({}),
    enabled: !!userId,
    // Never cached between visits: the form must start from what the server has now.
    gcTime: 0,
    staleTime: Infinity,
  });
  return (
    <Page title={t('title')}>
      <QueryState query={query}>{(data) => <Editor initial={data} />}</QueryState>
    </Page>
  );
}
