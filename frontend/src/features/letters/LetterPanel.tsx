import { useTranslation } from 'react-i18next';
import type { SessionState } from '../../api/contract';
import { Button } from '../../components/ui/button';
import { Dialog } from '../../components/ui/dialog';
import { LetterCreate } from './LetterCreate';
import { LetterEditor } from './LetterEditor';
import type { LetterDraft } from './useLetterDraft';

export function LetterPanel({ session, draft, setDraft }: { session: SessionState } & Pick<LetterDraft, 'draft' | 'setDraft'>) {
  return session.cover_letter_text == null ? <LetterCreate session={session} /> : <LetterEditor session={session} draft={draft} setDraft={setDraft} />;
}

export function LeaveLetter({ blocker }: Pick<LetterDraft, 'blocker'>) {
  const { t } = useTranslation('letter');
  return (
    <Dialog open={blocker.state === 'blocked'} onOpenChange={(open) => !open && blocker.reset?.()} title={t('leave.title')}>
      <p className="m-0">{t('leave.text')}</p>
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="destructive" onClick={() => blocker.proceed?.()}>{t('leave.go')}</Button>
        <Button onClick={() => blocker.reset?.()}>{t('leave.stay')}</Button>
      </div>
    </Dialog>
  );
}
