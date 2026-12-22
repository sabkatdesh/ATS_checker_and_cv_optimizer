import { X } from 'lucide-react';
import { Dialog as Radix } from 'radix-ui';
import { useRef, type ReactNode } from 'react';
import { cn } from '../cn';

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  closeLabel?: string;
  /** A sheet rises from the bottom on phones and is a dialog from md. */
  sheet?: boolean;
  /** Blocks closing and hides the page behind it. */
  blocking?: boolean;
  children: ReactNode;
}

export function Dialog({ open, onOpenChange, title, description, closeLabel, sheet, blocking, children }: Props) {
  const stop = (event: Event) => blocking && event.preventDefault();
  // Opened without a Radix trigger, so the control that had focus is remembered here.
  const opener = useRef<HTMLElement | null>(null);
  return (
    <Radix.Root open={open} onOpenChange={onOpenChange}>
      <Radix.Portal>
        <Radix.Overlay className={cn('fixed inset-0 z-[var(--z-sheet)]', blocking ? 'bg-bg' : 'bg-scrim')} />
        <Radix.Content
          onOpenAutoFocus={() => (opener.current = document.activeElement as HTMLElement | null)}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            opener.current?.focus();
          }}
          onEscapeKeyDown={stop}
          onPointerDownOutside={stop}
          onInteractOutside={stop}
          {...(description ? {} : { 'aria-describedby': undefined })}
          className={cn(
            'fixed z-[var(--z-modal)] flex max-h-[90dvh] flex-col gap-4 overflow-y-auto bg-surface-1 p-5 text-text shadow-2xl',
            sheet
              ? 'inset-x-0 bottom-0 rounded-t-xl pb-[calc(1.25rem+env(safe-area-inset-bottom))] md:inset-auto md:top-1/2 md:left-1/2 md:w-[min(44rem,92vw)] md:-translate-x-1/2 md:-translate-y-1/2 md:rounded-xl'
              : 'top-1/2 left-1/2 w-[min(28rem,92vw)] -translate-x-1/2 -translate-y-1/2 rounded-xl',
          )}
        >
          <div className="flex items-start justify-between gap-3">
            <Radix.Title className="m-0 text-xl font-semibold">{title}</Radix.Title>
            {closeLabel && !blocking && (
              <Radix.Close className="grid size-11 shrink-0 cursor-pointer place-items-center rounded-full bg-transparent text-text hover:bg-surface-2" aria-label={closeLabel}>
                <X size={20} aria-hidden />
              </Radix.Close>
            )}
          </div>
          {description && <Radix.Description className="m-0 text-muted">{description}</Radix.Description>}
          {children}
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  );
}
