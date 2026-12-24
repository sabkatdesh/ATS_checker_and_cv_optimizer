import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import type { Session } from '../../api/contract';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';
import { Card } from '../../components/ui/misc';

/** The one CV that wants attention: being made, waiting for answers, or just finished. */
export function Current({ session }: { session: Session }) {
  const { t } = useTranslation('app');
  const { api } = useServices();
  const { userId } = useAuth();
  const [now] = useState(() => Date.now());
  const waiting = session.status === 'awaiting_hitl';
  // Only the status carries how long the questions stay open.
  const state = useQuery({ queryKey: ['session', userId, session.thread_id], queryFn: () => api.getStatus(session.thread_id), enabled: waiting && !!userId });
  const left = state.data?.expires_at ? Math.max(1, Math.round((Date.parse(state.data.expires_at) - now) / 3_600_000)) : null;
  const text =
    session.status === 'complete' ? t('home.ready')
      : session.status === 'running' ? t('home.running')
        : waiting && left ? t('home.answers', { hours: left })
          : t('home.waiting');
  return (
    <Card className="border-2! border-accent!">
      <p className="m-0 font-semibold">{text}</p>
      <Link to={`/sessions/${session.thread_id}`} className="inline-flex min-h-11 items-center text-text">{t('home.open')}</Link>
    </Card>
  );
}
