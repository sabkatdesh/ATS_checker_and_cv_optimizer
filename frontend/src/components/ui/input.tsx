import type { InputHTMLAttributes, Ref, SelectHTMLAttributes, TextareaHTMLAttributes } from 'react';
import { cn } from '../cn';

const CONTROL =
  'w-full min-w-0 min-h-11 rounded-md border border-border bg-surface-1 px-3 text-base text-text ' +
  'placeholder:text-muted aria-invalid:border-danger aria-invalid:border-2 disabled:opacity-60';

export const Input = ({ className, ...props }: InputHTMLAttributes<HTMLInputElement> & { ref?: Ref<HTMLInputElement> }) => (
  <input className={cn(CONTROL, className)} {...props} />
);

export const Textarea = ({ className, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement> & { ref?: Ref<HTMLTextAreaElement> }) => (
  <textarea className={cn(CONTROL, 'py-3 leading-relaxed', className)} {...props} />
);

export const Select = ({ className, ...props }: SelectHTMLAttributes<HTMLSelectElement> & { ref?: Ref<HTMLSelectElement> }) => (
  <select className={cn(CONTROL, className)} {...props} />
);

export const Checkbox = ({ label, className, ...props }: InputHTMLAttributes<HTMLInputElement> & { label: string; ref?: Ref<HTMLInputElement> }) => (
  <label className={cn('flex min-h-11 cursor-pointer items-center gap-3', className)}>
    <input type="checkbox" className="size-5 shrink-0 accent-accent" {...props} />
    <span className="min-w-0">{label}</span>
  </label>
);
