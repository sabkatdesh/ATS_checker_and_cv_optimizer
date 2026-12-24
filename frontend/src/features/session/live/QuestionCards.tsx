import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '../../../components/ui/button';
import { Field } from '../../../components/ui/field';
import { Textarea } from '../../../components/ui/input';
import { Card } from '../../../components/ui/misc';
import { hasBengali } from '../../../components/UserText';
import type { Question } from '../../../jobs/jobProgress';

const MAX = 1000;

interface Props {
  questions: Question[];
  expiresAt: string | null | undefined;
  busy: boolean;
  onSend: (answers: Record<string, string>) => void;
  onSkip: () => void;
  onStop: () => void;
}

export function QuestionCards({ questions, expiresAt, busy, onSend, onSkip, onStop }: Props) {
  const { t } = useTranslation('live');
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [skipped, setSkipped] = useState<Record<string, boolean>>({});
  const [now] = useState(() => Date.now());
  const hours = expiresAt ? Math.max(1, Math.round((Date.parse(expiresAt) - now) / 3_600_000)) : null;

  function send() {
    const given = Object.fromEntries(
      questions.map((q) => [q.id, skipped[q.id] ? '' : (answers[q.id] ?? '').trim()]).filter(([, a]) => a),
    );
    if (Object.keys(given).length) onSend(given);
    else onSkip();
  }

  return (
    <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); if (!busy) send(); }}>
      <h2 className="m-0 text-xl font-semibold">{t('questions.title')}</h2>
      <p className="m-0 text-muted">{t('questions.lead')}</p>
      {hours !== null && <p className="m-0 text-sm text-muted">{t('questions.expires', { count: hours })}</p>}
      {questions.map((q) => (
        <Card key={q.id} className="flex flex-col gap-2">
          <Field label={q.text} hint={q.hint ?? undefined}>
            {(p) => (
              <Textarea {...p} rows={2} maxLength={MAX} disabled={skipped[q.id]} value={answers[q.id] ?? ''} className={hasBengali(answers[q.id] ?? '') ? 'font-bn' : undefined} onChange={(e) => setAnswers({ ...answers, [q.id]: e.target.value })} />
            )}
          </Field>
          <div className="flex items-center justify-between gap-2">
            <span className="text-sm text-muted tabular-nums">{t('questions.count', { count: (answers[q.id] ?? '').length })}</span>
            <Button variant="ghost" onClick={() => setSkipped({ ...skipped, [q.id]: !skipped[q.id] })}>
              {skipped[q.id] ? t('questions.unskip') : t('questions.skip')}
            </Button>
          </div>
        </Card>
      ))}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="lg" loading={busy}>{t('questions.send')}</Button>
        <Button variant="secondary" size="lg" disabled={busy} onClick={onSkip}>{t('questions.skipAll')}</Button>
        <Button variant="ghost" size="lg" onClick={onStop}>{t('stop.button')}</Button>
      </div>
    </form>
  );
}
