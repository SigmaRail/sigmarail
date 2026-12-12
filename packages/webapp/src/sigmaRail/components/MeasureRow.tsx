import { formatMeasure, measureLabel, NOT_RECORDED_HOVER, notRecordedLabel, useMeasureTerms } from "../lib/measures";
import type { RunMeasure } from "../lib/runListWords";
import { cn } from "../lib/utils";

/**
 * A run's measures on one line that wraps (#1003): each measure is one unbreakable item, so a
 * narrow row moves the last ones to a second line rather than cut a number off. `after` (the
 * time and the schedule) takes a line of its own under the measures and is the only part that
 * truncates. The row's name sits outside it and gives way first.
 *
 * Measures are named as the served glossary names them, so the row waits for the glossary,
 * loaded once with the app shell, rather than show a name that changes after its number.
 */
export function MeasureRow({
  measures,
  after,
  testIdPrefix,
  className,
}: {
  measures: RunMeasure[];
  after?: string | null;
  /** The row is `{prefix}-measures`, each measure `{prefix}-measure`, the trailing text `{prefix}-after`. */
  testIdPrefix: string;
  className?: string;
}) {
  const terms = useMeasureTerms();
  if (terms == null) return null;
  return (
    <div data-testid={`${testIdPrefix}-measures`} className={cn("flex min-w-0 flex-wrap items-baseline gap-x-2.5 gap-y-0.5", className)}>
      {measures.map(({ key, value }) => (
        <span
          key={key}
          data-testid={`${testIdPrefix}-measure`}
          className="whitespace-nowrap"
          title={value == null ? NOT_RECORDED_HOVER : undefined}
          aria-label={value == null ? notRecordedLabel(measureLabel(key, terms)) : undefined}
        >
          <span className="text-ink-muted">{measureLabel(key, terms)}</span>{" "}
          <span className="font-semibold tabular-nums text-ink">{formatMeasure(key, value)}</span>
        </span>
      ))}
      {after ? (
        <span data-testid={`${testIdPrefix}-after`} className="min-w-0 basis-full truncate text-ink-muted" title={after}>
          {after}
        </span>
      ) : null}
    </div>
  );
}
