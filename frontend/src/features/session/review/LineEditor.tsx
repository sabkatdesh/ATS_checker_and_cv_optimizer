import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useBlocker } from 'react-router';
import { Button } from '../../../components/ui/button';
import { Dialog } from '../../../components/ui/dialog';
import { Field } from '../../../components/ui/field';
import { Textarea } from '../../../components/ui/input';
import { hasBengali } from '../../../components/UserText';

interface Props {
  initial: string;
  max: number;
  onSave: (text: string) => void;
  onCancel: () => void;
}

export function LineEditor({ initial, max, onSave, onCancel }: Props) {
  const { t } = useTranslation('review');
  const [text, setText] = useState(initial);
  const [empty, setEmpty] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const done = useRef(false);
  const blocker = useBlocker(() => !done.current && text !== initial);

  useEffect(() => {
    box.current?.focus();
    box.current?.scrollIntoView?.({ block: 'center' });
  }, []);

  const save = () => {
    const trimmed = text.trim();
    if (!trimmed) return setEmpty(true);
    done.current = true;
    onSave(trimmed);
  };

  return (
    <div className="flex flex-col gap-2">
      <Field label={t('edit.label')} hint={t('edit.hint')} error={empty ? t('edit.empty') : undefined}>
        {(p) => (
          <Textarea
            {...p}
            ref={box}
            rows={3}
            maxLength={max}
            value={text}
            lang={hasBengali(text) ? 'bn' : undefined}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') onCancel();
              // Enter saves; Shift and Enter makes a new line.
              else if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                save();
              }
            }}
          />
        )}
      </Field>
      <p className="m-0 text-sm text-muted tabular-nums">{t('edit.count', { count: text.length, max })}</p>
      <div className="flex flex-wrap gap-2">
        <Button onClick={save}>{t('edit.save')}</Button>
        <Button variant="ghost" onClick={onCancel}>{t('edit.cancel')}</Button>
      </div>
      <Dialog open={blocker.state === 'blocked'} onOpenChange={(open) => !open && blocker.reset?.()} title={t('leave.title')}>
        <p className="m-0">{t('leave.text')}</p>
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="destructive" onClick={() => blocker.proceed?.()}>{t('leave.go')}</Button>
          <Button onClick={() => blocker.reset?.()}>{t('leave.stay')}</Button>
        </div>
      </Dialog>
    </div>
  );
}
