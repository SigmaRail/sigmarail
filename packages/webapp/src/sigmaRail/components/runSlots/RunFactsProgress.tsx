import { Button } from "@sb/webapp-core/components/ui/button";
import { formatDateRange, formatNumber, plural } from "../../lib/format";

/** Which sessions are loaded, and the button for the next page (#330, #418). */
export function RunFactsProgress({
  loaded,
  total,
  from,
  to,
  hasNext,
  loadingNext,
  onNext,
}: {
  loaded: number;
  total: number;
  from: string | null;
  to: string | null;
  hasNext: boolean;
  loadingNext: boolean;
  onNext: () => void;
}) {
  return (
    <div data-testid="run-facts-progress" className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-ink-muted">
      <span>
        {total === 0
          ? "This run recorded no sessions."
          : `${formatNumber(loaded)} of ${plural(total, "session")} loaded${from && to ? ` (${formatDateRange(from, to)})` : ""}.`}
      </span>
      {hasNext ? (
        <Button type="button" size="sm" variant="outline" disabled={loadingNext} onClick={onNext}>
          {loadingNext ? "Loading the next sessions…" : "Load the next sessions"}
        </Button>
      ) : null}
    </div>
  );
}

/** A plain line for what the run's record does not hold. */
export function NotRecorded({ children }: { children: React.ReactNode }) {
  return <p className="text-[11px] italic text-ink-muted">{children}</p>;
}
