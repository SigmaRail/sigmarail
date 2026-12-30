/** A small line of one measure's recent values; a gap where a value is missing. */
export function Sparkline({ values, className = "" }: { values: Array<number | null>; className?: string }) {
  const known = values.filter((v): v is number => v !== null);
  if (known.length < 2) return <span className={`inline-block h-6 w-24 ${className}`} aria-hidden="true" />;
  const min = Math.min(...known);
  const max = Math.max(...known);
  const span = max - min || 1;
  const W = 96;
  const H = 24;
  const step = W / Math.max(values.length - 1, 1);
  // Each run of known values is its own line, so a missing value is a gap, not a drop to zero.
  const runs: string[][] = [[]];
  values.forEach((value, i) => {
    if (value === null) {
      if (runs[runs.length - 1].length) runs.push([]);
      return;
    }
    runs[runs.length - 1].push(`${(i * step).toFixed(1)},${(H - 2 - ((value - min) / span) * (H - 4)).toFixed(1)}`);
  });
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className={`h-6 w-24 ${className}`} aria-hidden="true">
      {runs.filter((run) => run.length > 1).map((run, i) => (
        <polyline key={i} points={run.join(" ")} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" />
      ))}
    </svg>
  );
}
