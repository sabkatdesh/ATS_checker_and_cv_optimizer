import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router';
import type { SessionState } from '../../api/contract';
import { errorText } from '../../api/errors';
import { useServices } from '../../app/context';
import { useAuth } from '../../auth/auth';
import { Page } from '../../components/shell/Page';
import { EmptyState, QueryState } from '../../components/state/QueryState';
import { Button, buttonClass } from '../../components/ui/button';
import { Field } from '../../components/ui/field';
import { Textarea } from '../../components/ui/input';
import { SessionSummaryLink } from './SessionSummaryLink';
import { useSessions } from '../history/useSessions';

function Editor({ threadId, initial, pdfUrl }: { threadId: string; initial: string; pdfUrl?: string | null }) {
  const { t } = useTranslation('work');
  const { api } = useServices();
  const { userId } = useAuth();
  const queries = useQueryClient();
  // Seeded once: a refetch never overwrites what is being written.
  const [text, setText] = useState(initial);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  async function save() {
    setBusy(true);
    setNote(null);
    try {
      await api.saveCoverLetter(threadId, text);
      // Coming back must show this text, not the copy read before the save.
      queries.setQueriesData<SessionState>({ queryKey: ['session', userId, threadId] }, (s) => s && { ...s, cover_letter_text: text });
      void queries.invalidateQueries({ queryKey: ['sessions'] });
      setNote({ ok: true, text: t('letters.saved') });
    } catch (error) {
      setNote({ ok: false, text: errorText(error) });
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Field label={t('letters.label')}>
        {(p) => <Textarea {...p} rows={16} value={text} onChange={(e) => { setText(e.target.value); setNote(null); }} />}
      </Field>
      {note && <p role={note.ok ? 'status' : 'alert'} className="m-0 font-semibold">{note.text}</p>}
      <div className="flex flex-wrap gap-2">
        <Button loading={busy} onClick={() => void save()}>{t('letters.save')}</Button>
        {pdfUrl && <a href={pdfUrl} className={buttonClass('secondary')} target="_blank" rel="noreferrer">{t('letters.pdf')}</a>}
      </div>
      {pdfUrl && <p className="m-0 text-muted">{t('letters.pdfNote')}</p>}
    </>
  );
}

function One({ threadId }: { threadId: string }) {
  const { t } = useTranslation('work');
  const { api } = useServices();
  const { userId } = useAuth();
  const session = useQuery({ queryKey: ['session', userId, threadId], queryFn: () => api.getStatus(threadId), enabled: !!userId });
  return (
    <QueryState query={session}>
      {(data) =>
        data.cover_letter_text == null ? (
          <p className="m-0">{t('letters.none')}</p>
        ) : (
          <Editor threadId={threadId} initial={data.cover_letter_text} pdfUrl={data.cover_letter_pdf_url} />
        )
      }
    </QueryState>
  );
}

function All() {
  const { t } = useTranslation('work');
  const sessions = useSessions();
  return (
    <QueryState query={sessions}>
      {(all) => {
        const letters = all.filter((s) => s.cover_letter_text != null);
        if (!letters.length) return <EmptyState title={t('letters.empty')} action={<Link to="/new" className={buttonClass()}>{t('new.title')}</Link>} />;
        return (
          <ul className="m-0 flex list-none flex-col gap-2 p-0">
            {letters.map((s) => (
              <li key={s.thread_id}><SessionSummaryLink session={s} /></li>
            ))}
          </ul>
        );
      }}
    </QueryState>
  );
}

export function Component() {
  const { t } = useTranslation('work');
  const { id } = useParams();
  return <Page title={t('letters.title')}>{id ? <One key={id} threadId={id} /> : <All />}</Page>;
}
