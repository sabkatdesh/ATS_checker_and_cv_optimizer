import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import type { SessionState } from '../../api/contract';
import { buttonClass } from '../../components/ui/button';
import { Card } from '../../components/ui/misc';
import { ResultPreview } from '../templates/ResultPreview';

export function ResultView({ session }: { session: SessionState }) {
  const { t } = useTranslation('work');
  const before = session.pipeline?.ats_before;
  return (
    <div className="flex flex-col gap-4">
      <h2 className="m-0 text-xl font-semibold">{t('session.ready')}</h2>
      {session.ats_score != null && (
        <Card>
          <p className="m-0 text-muted">{t('session.score')}</p>
          <p className="m-0 text-7xl leading-none font-semibold tabular-nums">{session.ats_score}</p>
          {typeof before === 'number' && <p className="m-0 text-muted">{t('session.scoreBefore', { score: before })}</p>}
        </Card>
      )}
      {session.eligibility_score != null && <p className="m-0 text-muted">{t('session.fit', { score: session.eligibility_score })}</p>}
      <ResultPreview session={session} />
      {!session.pdf_url && <p role="alert" className="m-0 font-semibold text-danger">{t('session.noPdf')}</p>}
      <div className="flex flex-wrap gap-2">
        {session.pdf_url && <a href={session.pdf_url} className={buttonClass('primary', 'lg')} target="_blank" rel="noreferrer">{t('session.download')}</a>}
        {session.cover_letter_text != null && <Link to={`/cover-letters/${session.thread_id}`} className={buttonClass('secondary', 'lg')}>{t('session.editLetter')}</Link>}
        <Link to="/new" className={buttonClass('ghost', 'lg')}>{t('session.another')}</Link>
      </div>
    </div>
  );
}
