import type { ButtonHTMLAttributes, Ref } from 'react';
import { cn } from '../cn';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'secondary' | 'ghost' | 'destructive';
  size?: 'md' | 'lg' | 'icon';
  loading?: boolean;
  ref?: Ref<HTMLButtonElement>;
}

const VARIANT = {
  primary: 'bg-accent text-accent-contrast',
  secondary: 'border-2 border-accent bg-transparent text-text',
  ghost: 'bg-transparent text-text hover:bg-surface-2',
  destructive: 'border-2 border-danger bg-transparent text-danger',
};

const SIZE = { md: 'min-h-11 px-5 text-base', lg: 'min-h-14 px-7 text-lg', icon: 'size-11 p-0' };

export const buttonClass = (variant: keyof typeof VARIANT = 'primary', size: keyof typeof SIZE = 'md') =>
  cn(
    'inline-flex cursor-pointer items-center justify-center gap-2 rounded-full font-semibold no-underline',
    'transition-transform duration-150 active:scale-[0.97]',
    'disabled:cursor-not-allowed disabled:opacity-50 aria-busy:cursor-progress aria-busy:opacity-70',
    VARIANT[variant],
    SIZE[size],
  );

export function Button({ variant, size, loading, className, onClick, type = 'button', ...props }: ButtonProps) {
  return (
    <button
      type={type}
      className={cn(buttonClass(variant, size), className)}
      aria-busy={loading || undefined}
      onClick={(event) => {
        // A busy button stays focusable but does nothing, so a double tap sends once.
        if (loading) event.preventDefault();
        else onClick?.(event);
      }}
      {...props}
    />
  );
}
