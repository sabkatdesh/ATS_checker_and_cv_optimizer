import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation, useParams } from 'react-router';
import { ApiError, errorText } from '../../api/errors';
import { useServices } from '../../app/context';
import { Page } from '../../components/shell/Page';
import { ErrorState, Skeletons } from '../../components/state/QueryState';
import { UserText } from '../../components/UserText';
import { EndedView } from './live/EndedView';
import { LetterOptions } from './live/LetterOptions';
import { LiveView } from './live/LiveView';
import { QuestionCards } from './live/QuestionCards';
import { StopDialog } from './live/StopDialog';
import { ResultPage } from './result/ResultPage';
import { useSessionRun } from './useSessionRun';

export function Component() {
  const { id = '' } = useParams();
  // A new run gets fresh state.
  return <Run key={id} threadId={id} />;
}

type Refund = { captured: number; released: number };

function Run({ threadId }: { threadId: string }) {
  const { t } = useTranslation('live');
  const { api } = useServices();
  const state = useLocation().state as { jobId?: string } | null;
  const [resumedJob, setResumedJob] = useState<string | null>(null);
  const { session, progress, jobId } = useSessionRun(threadId, resumedJob ?? state?.jobId ?? null);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [stopped, setStopped] = useState<{ refund: Refund | null; quoted: Refund | null } | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const stopSent = useRef(false);
  const data = session.data;

  async function act(run: () => Promise<{ job_id?: string | null }>) {
    setBusy(true);
    setFailure(null);
    try {
      const result = await run();
      if (result.job_id) setResumedJob(result.job_id);
    } catch (error) {
      setFailure(errorText(error));
    }
    await session.refetch();
    setBusy(false);
  }

  async function stop(quoted: Refund | null) {
    setAsking(false);
    if (stopSent.current) return;
    stopSent.current = true;
    setStopped({ refund: null, quoted });
    setFailure(null);
    try {
      if (jobId) {
        const { data: result } = await api.cancelJob(jobId);
        setStopped({ refund: result.refund ?? null, quoted });
      } else await api.cancelSession(threadId);
    } catch (error) {
      // It ended first: the status below says how.
      if (!(error instanceof ApiError && error.code === 'JOB_NOT_CANCELLABLE')) {
        stopSent.current = false;
        setStopped(null);
        setFailure(errorText(error));
      }
    }
    await session.refetch();
  }

  const body = () => {
    if (!data) {
      if (session.error instanceof ApiError && session.error.status === 404) return <p className="m-0">{t('gone')}</p>;
      return session.isError ? <ErrorState error={session.error} onRetry={() => void session.refetch()} /> : <Skeletons />;
    }
    const stopping = !!stopped || progress.status === 'cancelling';
    switch (data.status) {
      case 'running':
        return <LiveView progress={progress} connection={progress.connection} since={data.created_at} letter={!!data.cover_letter_requested} stopping={stopping} onStop={() => setAsking(true)} />;
      case 'awaiting_hitl': {
        // Only the server's ids can be answered, so wait for them.
        const questions = data.questions.length ? data.questions : (progress.questions ?? []);
        if (!questions.length) return <Skeletons />;
        return (
          <QuestionCards
            questions={questions}
            expiresAt={data.expires_at ?? progress.expiresAt}
            busy={busy || stopping}
            onSend={(answers) => void act(() => api.reply(threadId, { answers }))}
            onSkip={() => void act(() => api.reply(threadId, { skipped: true }))}
            onStop={() => setAsking(true)}
          />
        );
      }
      case 'awaiting_cover_letter_options':
        return <LetterOptions busy={busy || stopping} onSend={(tone, length) => void act(() => api.coverLetterOptions(threadId, tone, length))} onStop={() => setAsking(true)} />;
      case 'complete': {
        const charged = data.refund?.captured ?? (stopped?.quoted ? stopped.quoted.captured + stopped.quoted.released : null);
        return (
          <>
            {stopped && <p role="status" className="m-0 font-semibold">{charged == null ? t('late.plain') : t('late.charged', { count: charged })}</p>}
            <ResultPage session={data} />
          </>
        );
      }
      default:
        return <EndedView status={data.status} refund={data.refund ?? progress.refund ?? stopped?.refund ?? null} errorCode={data.pipeline?.error_code ?? progress.errorCode} />;
    }
  };

  return (
    <Page title={data?.status === 'running' ? t('making') : t('title')} wide={data?.status === 'complete'}>
      {data?.title && (
        <p className="m-0 text-muted">
          <UserText>{data.company ? `${data.title}, ${data.company}` : data.title}</UserText>
        </p>
      )}
      {body()}
      {failure && <p role="alert" className="m-0 font-semibold text-danger">{failure}</p>}
      <StopDialog jobId={jobId} open={asking} onClose={() => setAsking(false)} onStop={(quoted) => void stop(quoted)} />
    </Page>
  );
}
