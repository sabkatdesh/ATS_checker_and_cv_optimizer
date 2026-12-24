export function Progress({ value, label }: { value: number; label: string }) {
  const pct = Math.round(Math.min(100, Math.max(0, value)));
  return (
    <div role="progressbar" aria-label={label} aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} className="h-2 w-full overflow-hidden rounded-full bg-hairline">
      <div className="h-full origin-left bg-accent motion-safe:transition-transform motion-safe:duration-500" style={{ transform: `scaleX(${pct / 100})` }} />
    </div>
  );
}
