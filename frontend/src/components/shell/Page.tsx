import { useEffect, useRef, type ReactNode } from 'react';
import { cn } from '../cn';

/** Every signed-in screen: one heading, which takes focus after navigation. */
export function Page({ title, wide, children }: { title: string; wide?: boolean; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    // Only when nothing else has claimed focus, such as a dialog.
    if (document.activeElement === document.body) heading.current?.focus({ preventScroll: true });
  }, []);
  return (
    <div className={cn('mx-auto flex w-full min-w-0 flex-col gap-4 px-4 py-5 md:px-8', wide ? 'max-w-5xl' : 'max-w-2xl')}>
      <h1 ref={heading} tabIndex={-1} className="m-0 text-3xl font-semibold focus-visible:outline-none">{title}</h1>
      {children}
    </div>
  );
}
