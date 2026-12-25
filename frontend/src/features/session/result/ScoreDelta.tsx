import { useTranslation } from 'react-i18next';
import type { Result } from '../../../api/resultContract';
import { Badge, Card } from '../../../components/ui/misc';

export function ScoreDelta({ score, fit }: { score: Result['score']; fit?: number | null }) {
  const { t } = useTranslation('result');
  const current = score.current ?? score.after;
  const before = score.before;
  const words = () => {
    if (before == null || current == null) return t('score.outOf');
    if (current === before) return t('score.same');
    return t(current > before ? 'score.upFrom' : 'score.downFrom', { before });
  };
  return (
    <Card className="flex flex-col gap-2">
      <h2 className="m-0 text-xl font-semibold">{t('score.title')}</h2>
      {!score.applies || current == null ? (
        <>
          <p className="m-0">{t('score.none')}</p>
          {fit != null && <p className="m-0 text-muted">{t('score.fit', { score: fit })}</p>}
        </>
      ) : (
        <p className="m-0 flex flex-wrap items-baseline gap-3">
          <span className="text-5xl leading-none font-semibold tabular-nums">{current}</span>
          <span className="text-muted">{words()}</span>
        </p>
      )}
      {score.missing.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 text-sm">
          <span>{t('score.missing')}</span>
          {score.missing.slice(0, 10).map((word) => <Badge key={word}>{word}</Badge>)}
        </div>
      )}
    </Card>
  );
}
