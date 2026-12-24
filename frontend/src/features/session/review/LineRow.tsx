import { useRef } from 'react';
import { useTranslation } from 'react-i18next';
import type { Line } from '../../../api/resultContract';
import { cn } from '../../../components/cn';
import { Button } from '../../../components/ui/button';
import { Badge, Card } from '../../../components/ui/misc';
import { UserText } from '../../../components/UserText';
import { LineEditor } from './LineEditor';
import type { Choice, Review } from './useReview';
import { wordDiff, type Part } from './wordDiff';

const lang = (text: string) => (/[ঀ-৿]/.test(text) ? 'bn' : undefined);

function Side({ label, sign, tone, parts, text }: { label: string; sign: string; tone: string; parts?: Part[]; text: string }) {
  return (
    <p lang={lang(text)} className={cn('m-0 min-w-0 rounded-md px-3 py-2 wrap-anywhere', tone)}>
      <span className="block text-sm font-semibold">
        <span aria-hidden>{sign} </span>
        {label}
      </span>
      {parts
        ? parts.map((part, i) =>
            part.type === 'add' ? <ins key={i} className="font-semibold underline-offset-4">{part.text}</ins>
              : part.type === 'remove' ? <del key={i}>{part.text}</del>
                : <span key={i}>{part.text}</span>,
          )
        : text}
    </p>
  );
}

function Body({ line, text, decision }: { line: Line; text: string | null | undefined; decision: string }) {
  const { t } = useTranslation('review');
  if (line.state === 'unchanged' && decision !== 'edited') return <p className="m-0"><UserText>{text ?? ''}</UserText></p>;
  const before = line.before ?? '';
  const after = decision === 'edited' ? (text ?? '') : (line.after ?? '');
  const parts = before && after ? wordDiff(before, after) : undefined;
  return (
    <div className="grid gap-2 lg:grid-cols-2">
      {before && <Side label={after ? t('side.before') : t('side.removed')} sign="−" tone="bg-diff-remove" text={before} parts={parts?.filter((p) => p.type !== 'add')} />}
      {after && <Side label={before ? t('side.after') : t('side.added')} sign="+" tone="bg-diff-add" text={after} parts={parts?.filter((p) => p.type !== 'remove')} />}
    </div>
  );
}

interface Props {
  line: Line;
  review: Review;
  editing: boolean;
  onEdit: (id: string | null) => void;
}

export function LineRow({ line, review, editing, onEdit }: Props) {
  const { t } = useTranslation('review');
  const { decision, text } = review.chosen(line);
  const opener = useRef<HTMLButtonElement>(null);
  // The words on the buttons say what happens to this kind of line.
  const kind = line.state === 'added' ? 'added' : line.state === 'removed' ? 'removed' : 'changed';
  const choose = (choice: Choice) => review.decide({ [line.id]: choice });
  const close = () => {
    onEdit(null);
    setTimeout(() => opener.current?.focus(), 0);
  };
  return (
    <Card className={cn(editing && 'border-2 border-accent')}>
      <article className="flex flex-col gap-2">
        <Body line={line} text={text} decision={decision} />
        {decision === 'edited' && <p className="m-0"><Badge>{t('fromYou')}</Badge></p>}
        {line.reason && decision !== 'edited' && <p className="m-0 text-sm text-muted">{t('why', { reason: line.reason })}</p>}
        {editing ? (
          <LineEditor
            initial={text ?? line.after ?? line.before ?? ''}
            max={line.section === 'professional_summary' ? 1200 : 2000}
            onCancel={close}
            onSave={(value) => {
              choose({ decision: 'edited', text: value });
              close();
            }}
          />
        ) : (
          <div className="flex flex-wrap gap-2">
            {line.state !== 'unchanged' && (
              <>
                <Button variant="secondary" aria-pressed={decision === 'accepted'} className={cn(decision === 'accepted' && 'bg-surface-3')} onClick={() => choose(null)}>
                  {t(`keep.${kind}`)}
                </Button>
                <Button variant="secondary" aria-pressed={decision === 'rejected'} className={cn(decision === 'rejected' && 'bg-surface-3')} onClick={() => choose({ decision: 'rejected' })}>
                  {t(`reject.${kind}`)}
                </Button>
              </>
            )}
            {line.editable !== false && kind !== 'removed' && (
              <Button ref={opener} variant="ghost" onClick={() => onEdit(line.id)}>{t('edit.open')}</Button>
            )}
          </div>
        )}
      </article>
    </Card>
  );
}
