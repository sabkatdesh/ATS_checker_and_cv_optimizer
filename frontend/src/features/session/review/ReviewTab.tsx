import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { errorText } from '../../../api/errors';
import type { Line, Result } from '../../../api/resultContract';
import { Button } from '../../../components/ui/button';
import { UserText } from '../../../components/UserText';
import i18n from '../../../i18n/index';
import { LineRow } from './LineRow';
import type { Review } from './useReview';

const sectionName = (key: string) =>
  i18n.exists(`review:section.${key}`)
    ? i18n.t(`review:section.${key}` as 'review:status.saved')
    : key.charAt(0).toUpperCase() + key.slice(1).replace(/_/g, ' ');

interface Props {
  result: Result;
  review: Review;
  editing: string | null;
  onEdit: (id: string | null) => void;
}

export function ReviewTab({ result, review, editing, onEdit }: Props) {
  const { t } = useTranslation('review');
  const [every, setEvery] = useState(false);
  const shown = (line: Line) => every || line.state !== 'unchanged' || review.chosen(line).decision !== 'accepted' || line.id === editing;
  const sections = result.sections
    .map((s) => ({ ...s, entries: s.entries.map((e) => ({ ...e, shown: e.lines.filter(shown) })).filter((e) => e.shown.length) }))
    .filter((s) => s.entries.length);
  const status = review.saving ? 'saving' : review.unsaved ? 'unsaved' : 'saved';

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span role="status" className="text-sm text-muted">{t(`status.${status}`)}</span>
        <Button variant="ghost" aria-pressed={every} onClick={() => setEvery(!every)}>{every ? t('changedOnly') : t('everyLine')}</Button>
      </div>
      {review.failure != null && !review.saving && (
        <div role="alert" className="flex flex-wrap items-center gap-3 font-semibold text-danger">
          <span>{review.conflict ? t('conflict') : errorText(review.failure)}</span>
          <Button variant="secondary" onClick={review.retry}>{t('retry')}</Button>
        </div>
      )}
      {!sections.length && <p className="m-0">{t('none')}</p>}
      {sections.map((section) => (
        <section key={section.key} className="flex flex-col gap-3">
          <h2 className="m-0 text-xl font-semibold">{sectionName(section.key)}</h2>
          {section.entries.map((entry, i) => {
            const changed = entry.shown.filter((l) => l.state !== 'unchanged');
            return (
              <div key={i} className="flex flex-col gap-2">
                {entry.label && <h3 className="m-0 text-base font-semibold"><UserText>{entry.label}</UserText></h3>}
                {changed.length > 1 && (
                  <div className="flex flex-wrap gap-2">
                    <Button variant="secondary" onClick={() => review.decide(Object.fromEntries(changed.map((l) => [l.id, null])))}>{t('keepAll')}</Button>
                    <Button variant="secondary" onClick={() => review.decide(Object.fromEntries(changed.map((l) => [l.id, { decision: 'rejected' as const }])))}>{t('originalAll')}</Button>
                  </div>
                )}
                {entry.shown.map((line) => (
                  <LineRow key={line.id} line={line} review={review} editing={editing === line.id} onEdit={onEdit} />
                ))}
              </div>
            );
          })}
        </section>
      ))}
    </div>
  );
}
