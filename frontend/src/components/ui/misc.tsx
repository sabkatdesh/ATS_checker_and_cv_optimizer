import type { HTMLAttributes, ReactNode } from 'react';
import { cn } from '../cn';

export const Skeleton = ({ className }: { className?: string }) => (
  <div aria-hidden className={cn('animate-pulse rounded-md bg-surface-2', className)} />
);

const TONE = {
  neutral: 'bg-surface-2 text-text',
  success: 'bg-diff-add text-text',
  warning: 'bg-highlight-ai text-text',
  danger: 'bg-diff-remove text-text',
};

export const Badge = ({ tone = 'neutral', children }: { tone?: keyof typeof TONE; children: ReactNode }) => (
  <span className={cn('inline-flex items-center rounded-full px-3 py-0.5 text-sm font-semibold', TONE[tone])}>
    {children}
  </span>
);

export const Card = ({ className, ...props }: HTMLAttributes<HTMLDivElement>) => (
  <div className={cn('min-w-0 rounded-lg border border-hairline bg-surface-1 p-4 md:p-5', className)} {...props} />
);
