import { useEffect, useState } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";

/** After this long a pending request says what it is waiting for (issue #418). */
export const SLOW_REQUEST_MS = 3_000;

/** True once `active` has stayed true for `ms`; false again as soon as it stops. */
export function useSlowPending(active: boolean, ms: number = SLOW_REQUEST_MS): boolean {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!active) {
      setSlow(false);
      return;
    }
    const timer = window.setTimeout(() => setSlow(true), ms);
    return () => window.clearTimeout(timer);
  }, [active, ms]);
  return slow;
}

/** Short text for an error of unknown shape. */
export function errorText(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message) return error.message;
  if (typeof error === "string" && error) return error;
  return fallback;
}

/** A request that failed: what failed, why, and a Retry. */
export function RequestError({
  what,
  error,
  onRetry,
  retrying = false,
  testId,
}: {
  /** What could not be done, e.g. "Could not load strategies". */
  what: string;
  error?: unknown;
  onRetry?: () => void;
  retrying?: boolean;
  testId?: string;
}) {
  const detail = error == null ? "" : errorText(error, "");
  return (
    <div
      role="alert"
      data-testid={testId}
      className="flex flex-wrap items-center justify-between gap-2 rounded border border-danger/30 bg-danger-soft px-3 py-2 text-[12px] text-danger"
    >
      <span className="min-w-0 [overflow-wrap:anywhere]">
        {what}
        {detail ? `: ${detail}` : "."}
      </span>
      {onRetry ? (
        <Button type="button" size="sm" variant="outline" onClick={onRetry} disabled={retrying}>
          {retrying ? "Retrying…" : "Retry"}
        </Button>
      ) : null}
    </div>
  );
}

/** A request still running: a spinner, and after a few seconds what it is waiting for. */
export function RequestPending({
  label,
  slowLabel,
  testId,
  className = "",
}: {
  /** Shown at once, e.g. "Loading strategies…". */
  label: string;
  /** Shown once the request has been pending a few seconds. */
  slowLabel: string;
  testId?: string;
  className?: string;
}) {
  const slow = useSlowPending(true);
  return (
    <div
      role="status"
      aria-live="polite"
      data-testid={testId}
      className={`flex items-center gap-2 text-[12px] text-ink-muted ${className}`}
    >
      <span className="h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-accent border-t-transparent" aria-hidden="true" />
      <span>
        {label}
        {slow ? <span className="block text-[11px] text-ink-faint">{slowLabel}</span> : null}
      </span>
    </div>
  );
}
