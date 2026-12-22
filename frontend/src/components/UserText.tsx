import type { ElementType, ReactNode } from 'react';
import { cn } from './cn';

export const hasBengali = (text: string) => /[ঀ-৿]/.test(text);

interface Props {
  as?: ElementType;
  clamp?: 1 | 2 | 3;
  className?: string;
  children: string;
}

const CLAMP = { 1: 'line-clamp-1', 2: 'line-clamp-2', 3: 'line-clamp-3' };

/** Text a person typed: wraps anywhere and gets the Bengali face when needed. */
export function UserText({ as: Tag = 'span', clamp, className, children }: Props): ReactNode {
  return (
    <Tag className={cn('wrap-anywhere', hasBengali(children) && 'font-bn', clamp && CLAMP[clamp], className)}>
      {children}
    </Tag>
  );
}
