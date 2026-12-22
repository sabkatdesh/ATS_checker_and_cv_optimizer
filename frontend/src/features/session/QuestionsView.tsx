import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Textarea } from '../../components/ui/input';
import type { Question } from '../../jobs/jobProgress';

interface Props {
  questions: Question[];
  busy: boolean;
  onSend: (answers: Record<string, string>) => void;
  onSkip: () => void;
  onStop: () => void;
}

export function QuestionsView({ questions, busy, onSend, onSkip, onStop }: Props) {
  const { t } = useTranslation('work');
  const [answers, setAnswers] = useState<Record<string, string>>({});
  return (
    <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); if (!busy) onSend(answers); }}>
      <h2 className="m-0 text-xl font-semibold">{t('session.questions')}</h2>
      <p className="m-0 text-muted">{t('session.questionsLead')}</p>
      {questions.map((q) => (
        <Field key={q.id} label={q.text} hint={q.hint ?? undefined}>
          {(p) => <Textarea {...p} rows={2} value={answers[q.id] ?? ''} onChange={(e) => setAnswers({ ...answers, [q.id]: e.target.value })} />}
        </Field>
      ))}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" loading={busy}>{t('session.send')}</Button>
        <Button variant="secondary" disabled={busy} onClick={onSkip}>{t('session.skip')}</Button>
        <Button variant="ghost" onClick={onStop}>{t('session.stop')}</Button>
      </div>
    </form>
  );
}
