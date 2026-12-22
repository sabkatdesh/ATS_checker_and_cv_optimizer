import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Select } from '../../components/ui/input';

export function LetterOptionsView({ busy, onSend, onStop }: { busy: boolean; onSend: (tone: string, length: string) => void; onStop: () => void }) {
  const { t } = useTranslation('work');
  const [tone, setTone] = useState('formal');
  const [length, setLength] = useState('short');
  return (
    <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); if (!busy) onSend(tone, length); }}>
      <h2 className="m-0 text-xl font-semibold">{t('session.letterOptions')}</h2>
      <Field label={t('new.tone')}>
        {(p) => (
          <Select {...p} value={tone} onChange={(e) => setTone(e.target.value)}>
            <option value="formal">{t('new.formal')}</option>
            <option value="conversational">{t('new.conversational')}</option>
          </Select>
        )}
      </Field>
      <Field label={t('new.length')}>
        {(p) => (
          <Select {...p} value={length} onChange={(e) => setLength(e.target.value)}>
            <option value="short">{t('new.short')}</option>
            <option value="standard">{t('new.standard')}</option>
          </Select>
        )}
      </Field>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" loading={busy}>{t('session.writeLetter')}</Button>
        <Button variant="ghost" onClick={onStop}>{t('session.stop')}</Button>
      </div>
    </form>
  );
}
