import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import type { SessionState } from '../../../api/contract';
import { errorText } from '../../../api/errors';
import type { Result } from '../../../api/resultContract';
import { QueryState } from '../../../components/state/QueryState';
import { buttonClass } from '../../../components/ui/button';
import { Card } from '../../../components/ui/misc';
import { Tabs } from '../../../components/ui/tabs';
import { LeaveLetter, LetterPanel } from '../../letters/LetterPanel';
import { useLetterDraft } from '../../letters/useLetterDraft';
import { ResultPreview } from '../../templates/ResultPreview';
import { ReviewTab } from '../review/ReviewTab';
import { useReview } from '../review/useReview';
import { DownloadButton } from './DownloadButton';
import { ScoreDelta } from './ScoreDelta';
import { TrustPanel } from './TrustPanel';
import { useResult } from './useResult';

function Notices({ result, returned }: { result: Result; returned: number }) {
  const { t } = useTranslation('result');
  const has = (code: string) => result.warnings.includes(code);
  const notes: [title: string, text: string][] = [];
  if (has('CLASSIC_FALLBACK')) notes.push([t('notice.fallback'), t('notice.fallbackText')]);
  if (has('COVER_LETTER_SKIPPED')) notes.push([t('notice.letter'), '']);
  if (result.trust.unusual_instructions) notes.push([t('notice.instructions'), '']);
  if (!notes.length && !returned) return null;
  return (
    <Card className="flex flex-col gap-2">
      {notes.map(([title, text]) => (
        <p key={title} className="m-0">
          <strong>{title}</strong> {text}
        </p>
      ))}
      {returned > 0 && <p className="m-0">{t('notice.returned', { count: returned })}</p>}
    </Card>
  );
}

export function ResultPage({ session }: { session: SessionState }) {
  const { t } = useTranslation('result');
  const id = session.thread_id;
  const { query, save } = useResult(id);
  const [tab, setTab] = useState('preview');
  const [previewing, setPreviewing] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  // Held above the tabs, so switching tabs loses nothing.
  const review = useReview(save);
  const letter = useLetterDraft();

  const check = (result: Result) => {
    const first = result.trust.claims.find((c) => c.state === 'open' && c.severity === 'hard');
    const node = first && document.getElementById(`claim-${first.id}`);
    node?.focus();
    node?.scrollIntoView?.({ block: 'center' });
  };

  return (
    <QueryState query={query}>
      {(result) => {
        const changes = result.counts.changed + result.counts.added + result.counts.removed;
        return (
          <>
            <Notices result={result} returned={session.refund?.released ?? 0} />
            <Tabs
              label={t('tabs.label')}
              value={tab}
              onChange={setTab}
              tabs={[
                {
                  id: 'preview',
                  label: t('tabs.preview'),
                  content: (
                    <div className="flex flex-col gap-4 lg:grid lg:grid-cols-[minmax(0,1fr)_22rem] lg:grid-rows-[auto_1fr] lg:items-start">
                      <div className="flex min-w-0 flex-col gap-3 lg:row-span-2">
                        <p className="m-0 text-sm font-semibold">
                          {t('chip.changes', { count: changes })}
                          {result.trust.open_hard > 0 && ` · ${t('chip.toCheck', { count: result.trust.open_hard })}`}
                        </p>
                        <ResultPreview session={session} rev={result.rev} onPreviewing={setPreviewing} />
                      </div>
                      <div className="flex min-w-0 flex-col gap-4">
                        <TrustPanel trust={result.trust} busy={save.isPending} onChoose={(claim, choice) => save.mutate({ claims: { [claim]: choice } })} onEdit={(line) => { setEditing(line); setTab('changes'); }} />
                        {save.error && <p role="alert" className="m-0 font-semibold text-danger">{errorText(save.error)}</p>}
                        <ScoreDelta score={result.score} fit={session.eligibility_score} />
                        <div className="flex flex-wrap gap-2">
                          <Link to="/new" className={buttonClass('ghost')}>{t('another')}</Link>
                        </div>
                      </div>
                      {!previewing && (
                        <div className="sticky bottom-[calc(3.5rem+env(safe-area-inset-bottom))] -mx-4 border-t border-hairline bg-surface-1 px-4 py-3 md:bottom-0 lg:static lg:col-start-2 lg:row-start-1 lg:mx-0 lg:border-0 lg:bg-transparent lg:p-0">
                          <DownloadButton sessionId={id} kind="cv" label={t('download.cv')} open={result.trust.open_hard} onCheck={() => check(result)}
                            unsaved={review.unsaved && review.failure ? 'failed' : review.unsaved || save.isPending ? 'saving' : undefined}
                            onRetry={review.retry} />
                        </div>
                      )}
                    </div>
                  ),
                },
                {
                  id: 'changes',
                  label: <>{t('tabs.changes')} <span className="tabular-nums">{changes}</span></>,
                  content: <ReviewTab result={result} review={review} editing={editing} onEdit={setEditing} />,
                },
                { id: 'letter', label: t('tabs.letter'), content: <LetterPanel session={session} draft={letter.draft} setDraft={letter.setDraft} /> },
              ]}
            />
            <LeaveLetter blocker={letter.blocker} />
          </>
        );
      }}
    </QueryState>
  );
}
