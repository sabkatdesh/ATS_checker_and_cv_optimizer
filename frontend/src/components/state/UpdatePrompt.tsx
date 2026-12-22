import { useTranslation } from 'react-i18next';
import { Button } from '../ui/button';

/** A new version never takes over by itself, so typed text is not lost to a reload. */
export function UpdatePrompt({ ready, update }: { ready: boolean; update: () => void }) {
  const { t } = useTranslation();
  if (!ready) return null;
  return (
    <div role="status" className="fixed inset-x-3 bottom-20 z-[var(--z-toast)] mx-auto flex max-w-md items-center justify-between gap-3 rounded-xl border border-hairline bg-surface-1 p-3 text-text shadow-2xl md:bottom-4">
      <span>{t('update.text')}</span>
      <Button onClick={update}>{t('update.action')}</Button>
    </div>
  );
}
