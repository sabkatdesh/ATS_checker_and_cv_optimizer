import { cn } from './cn';
import { MARK, MARK_TINY } from './logoPaths';

interface Props {
  /** Show the written name too: only where someone first meets the product. */
  withName?: boolean;
  size?: number;
  /** Lines lit so far (0 to 4) while a CV is generated; omit for the resting mark. */
  lit?: number;
  className?: string;
}

const NAME = 'CV Optimizer';

export function Logo({ withName, size = 32, lit, className }: Props) {
  const paths = size < 32 && lit === undefined ? MARK_TINY : MARK;
  const sunCount = paths.length === 3 ? 1 : 2;
  const mark = (
    <svg
      viewBox="0 0 64 64"
      width={size}
      height={size}
      className="shrink-0"
      {...(withName ? { 'aria-hidden': true } : { role: 'img', 'aria-label': NAME })}
    >
      {paths.map((d, i) => (
        <path
          key={d}
          d={d}
          fill={i < sunCount && lit === undefined ? 'var(--sun)' : 'currentColor'}
          opacity={lit === undefined || i < lit ? 1 : 0.24}
          className="transition-opacity duration-500"
        />
      ))}
    </svg>
  );
  if (!withName) return <span className={cn('inline-flex', className)}>{mark}</span>;
  return (
    <span className={cn('inline-flex items-center gap-2 font-semibold tracking-tight', className)}>
      {mark}
      <span style={{ fontSize: size * 0.72 }}>{NAME}</span>
    </span>
  );
}
