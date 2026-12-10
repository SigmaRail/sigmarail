import { Component, useEffect, useState, type ReactNode } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { ApiError } from "../api/httpErrors";

/** How often a finished run's report is asked for again while its results are still written. */
export const REPORT_PREPARE_RETRY_MS = 3_000;
/** About two minutes of asking before a missing report counts as a real failure. */
export const REPORT_PREPARE_TRIES = 40;
/** After this long a load says what it is waiting for, not just "Loading". */
export const REPORT_SLOW_MS = 4_000;

/**
 * True when a report request failed only because the finished run's results aren't written yet
 * (#860): the server answers 404 until they are. Worth asking again, never an error to show.
 */
export function reportNotReady(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

/** The report query's retry rule: keep asking while the report is being prepared. */
export function retryReport(failureCount: number, error: unknown): boolean {
  return reportNotReady(error) && failureCount < REPORT_PREPARE_TRIES;
}

function useSecondsSince(): number {
  const [start] = useState(() => Date.now());
  const [now, setNow] = useState(start);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1_000);
    return () => window.clearInterval(timer);
  }, []);
  return Math.floor((now - start) / 1_000);
}

/**
 * The run page while a finished run's report is on its way (#860): "Run finished. Preparing the
 * report…" while its results are written, and, once a load takes a while, what it waits for.
 */
export function RunReportWaiting({ preparing }: { preparing: boolean }) {
  const seconds = useSecondsSince();
  const slow = seconds * 1_000 >= REPORT_SLOW_MS;
  return (
    <div role="status" data-testid="run-report-waiting" className="flex flex-1 flex-col items-center justify-center gap-1 p-8 text-center">
      <p className="text-[13px] font-medium text-ink">{preparing ? "Run finished. Preparing the report…" : "Loading report…"}</p>
      {slow ? (
        <p className="max-w-md text-[12px] text-ink-muted">
          {preparing
            ? "Waiting for the run's results to be saved, then reading them."
            : "Waiting for the server to read this run's results, trades and daily values."}{" "}
          <span className="font-mono tabular-nums">{seconds} s</span>
        </p>
      ) : null}
    </div>
  );
}

/** A report that really can't be loaded (#860): why, in plain words, and Retry. */
export function RunReportFailed({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const reason = reportNotReady(error)
    ? "The run finished, but its results still weren't saved after about two minutes."
    : error instanceof Error && error.message
      ? error.message
      : "The server ran into a problem.";
  return (
    <div className="flex flex-1 items-center justify-center p-8">
      <div role="alert" data-testid="run-report-failed" className="max-w-md space-y-2 rounded border border-danger/30 bg-danger-soft px-4 py-3 text-[12px] text-danger">
        <p className="font-semibold">The report couldn't be loaded.</p>
        <p>{reason}</p>
        <Button type="button" size="sm" variant="outline" onClick={onRetry}>
          Retry
        </Button>
      </div>
    </div>
  );
}

/**
 * Keeps one part of a run's report from blanking the page (#860): a part that throws while it
 * draws (a figure the server didn't send, say) shows why and a Retry, and the rest of the report
 * stays. `whole` is the report itself, which falls back to "The report couldn't be loaded."
 */
export class ReportPartBoundary extends Component<
  { children: ReactNode; whole?: boolean; onRetry?: () => void },
  { error: Error | null }
> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error) {
    console.error("[report part]", error);
  }

  private retry = () => {
    this.props.onRetry?.();
    this.setState({ error: null });
  };

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    if (this.props.whole) return <RunReportFailed error={error} onRetry={this.retry} />;
    return (
      <div role="alert" data-testid="report-part-failed" className="space-y-2 rounded border border-line bg-surface px-3 py-2 text-[12px] text-ink-muted">
        <p>This part of the report couldn't be shown: {error.message || "it ran into a problem"}.</p>
        <Button type="button" size="sm" variant="outline" onClick={this.retry}>
          Retry
        </Button>
      </div>
    );
  }
}
