import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useLocation, useParams } from 'react-router';
import { asResult } from '../../api/endpoints';
import { ApiError, errorText } from '../../api/errors';
import { useServices } from '../../app/context';
import { Page } from '../../components/shell/Page';
import { ErrorState, Skeletons } from '../../components/state/QueryState';
import { Button, buttonClass } from '../../components/ui/button';
import { Dialog } from '../../components/ui/dialog';
import { isRunGone, stoppedNotice } from '../../jobs/activeRun';
import { cancelledNotice, cancelNotice, cancelWarning, stopWarning } from '../../jobs/cancelText';
import { stopOutcome } from '../../jobs/runProgress';
import { LetterOptionsView } from './LetterOptionsView';
import { QuestionsView } from './QuestionsView';
import { ResultView } from './ResultView';
import { RunningView } from './RunningView';
import { useSessionRun } from './useSessionRun';

export function Component() {
  const { id = '' } = useParams();
  // A new run gets fresh state.
  return <Run key={id} threadId={id} />;
}

function Run({ threadId }: { threadId: string }) {
  const { t } = useTranslation('work');
  const { api } = useServices();
  const state = useLocation().state as { jobId?: string } | null;
  const [resumedJob, setResumedJob] = useState<string | null>(null);
  const { session, progress, jobId } = useSessionRun(threadId, resumedJob ?? state?.jobId ?? null);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const data = session.data;
  const paused = data?.status === 'awaiting_hitl' || data?.status === 'awaiting_cover_letter_options';

  async function act(run: () => Promise<{ job_id?: string | null }>) {
    setBusy(true);
    setFailure(null);
    try {
      const result = await run();
      if (result.job_id) setResumedJob(result.job_id);
      await session.refetch();
    } catch (error) {
      setFailure(errorText(error));
      await session.refetch();
    } finally {
      setBusy(false);
    }
  }

  async function stop() {
    setAsking(false);
    setBusy(true);
    setFailure(null);
    const result = paused || !jobId ? await asResult(api.cancelSession(threadId)) : await asResult(api.cancelJob(jobId));
    setBusy(false);
    if (result.ok) {
      const body = result.data as { status?: string; credits_returned?: number; refund?: { captured: number; released: number } };
      setNotice(body.refund !== undefined ? (stopOutcome({ ...result, data: body })?.notice ?? null) : cancelNotice(body));
    } else if (!isRunGone(result)) {
      setFailure(errorText(new ApiError({ kind: 'problem', status: result.status, code: String(result.data.code) })));
    }
    await session.refetch();
  }

  const refundNote = progress.status === 'cancelled' ? cancelledNotice(progress.refund) : notice;
  const questions = progress.questions ?? data?.gaps.map((text, i) => ({ id: String(i), text })) ?? [];

  const body = () => {
    if (!data) {
      if (session.error instanceof ApiError && session.error.status === 404) return <p className="m-0">{t('session.gone')}</p>;
      return session.isError ? <ErrorState error={session.error} onRetry={() => void session.refetch()} /> : <Skeletons />;
    }
    switch (data.status) {
      case 'running':
        return <RunningView progress={progress} connection={progress.connection} stopping={busy || progress.status === 'cancelling'} onStop={() => setAsking(true)} />;
      case 'awaiting_hitl':
        return (
          <QuestionsView
            questions={questions}
            busy={busy}
            onSend={(answers) =>
              void act(() =>
                progress.questions
                  ? api.reply(threadId, { answers })
                  : api.reply(threadId, { user_qna: questions.map((q, i) => `Q${i + 1}: ${q.text}\nA${i + 1}: ${answers[q.id] ?? ''}`).join('\n\n') }),
              )
            }
            onSkip={() => void act(() => api.reply(threadId, { skipped: true }))}
            onStop={() => setAsking(true)}
          />
        );
      case 'awaiting_cover_letter_options':
        return <LetterOptionsView busy={busy} onSend={(tone, length) => void act(() => api.coverLetterOptions(threadId, tone, length))} onStop={() => setAsking(true)} />;
      case 'complete':
        return <ResultView session={data} />;
      default:
        return (
          <div className="flex flex-col items-start gap-3">
            <p className="m-0 text-xl font-semibold">
              {data.status === 'cancelled' || data.status === 'expired'
                ? stoppedNotice(data.status)
                : data.status === 'ineligible'
                  ? t('session.ineligible')
                  : t('session.failed')}
            </p>
            {data.status === 'error' && progress.refund && <p className="m-0">{t('session.refunded', { count: progress.refund.released })}</p>}
            <Link to="/new" className={buttonClass()}>{t('session.another')}</Link>
          </div>
        );
    }
  };

  return (
    <Page title={data?.status === 'running' ? t('session.making') : t('session.title')}>
      {body()}
      {refundNote && <p role="status" className="m-0 font-semibold">{refundNote}</p>}
      {failure && <p role="alert" className="m-0 font-semibold text-danger">{failure}</p>}
      <Dialog open={asking} onOpenChange={setAsking} title={t('session.stopTitle')} description={paused ? cancelWarning(data.status) : stopWarning()}>
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="secondary" onClick={() => setAsking(false)}>{t('session.keepGoing')}</Button>
          <Button variant="destructive" onClick={() => void stop()}>{t('session.stopConfirm')}</Button>
        </div>
      </Dialog>
    </Page>
  );
}
