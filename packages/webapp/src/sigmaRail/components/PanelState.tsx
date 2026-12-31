import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Button } from "@sb/webapp-core/components/ui/button";
import { READ_REFUSAL_FALLBACK, refusalOf, type Refusal } from "../api/httpErrors";
import { PROBLEM_LOOK } from "./ruleFieldPicker/FieldNotice";
import { errorText, SLOW_REQUEST_MS } from "./RequestState";
import { TryAgainButton } from "./TryAgainButton";

/**
 * One way to show a panel's first load (#1000): loading, failed, empty or refused, at three
 * sizes. Studio words loading, failed and empty; a refusal is the server's sentence, shown as
 * served (ADR 0103). A refetch with data already on screen is the `UpdatingBadge`'s, not this.
 */

/** After this long a load says it is taking longer than usual, and offers Try again. */
export const LONG_WAIT_MS = 30_000;
const LONG_WAIT = "This is taking longer than usual.";

/** A step Studio offers from an empty panel: a button, or a link when it has an address. */
export type NextStep = { label: string; onClick?: () => void; to?: string };

export type LoadingStatus = {
  kind: "loading";
  /** What is loading, in the page's own words: "backtests", "this strategy". */
  what: string;
  /** What the load waits on, said from 3 s: "the server to read the run's trades". */
  waitingOn?: string;
  /** False leaves out the seconds counted from 3 s; the 30 s text and Try again stay. */
  elapsed?: boolean;
  /** Offered from 30 s. */
  onRetry?: () => void;
};
export type FailedStatus = {
  kind: "failed";
  what: string;
  error: unknown;
  onRetry: () => void;
  retrying?: boolean;
  /** What failed to happen, when it wasn't a load: "check" reads "Couldn't check {what}." */
  verb?: string;
};
export type EmptyStatus = { kind: "empty"; text: string; next?: NextStep };
export type RefusedStatus = { kind: "refused" } & Refusal;
/** Nothing can load until the author fixes a problem with the query; the sentence says which (#1385). */
export type WaitsStatus = { kind: "waits"; message: string };
export type ReadyStatus = { kind: "ready" };

/** Any state, for a one-line or table-row place, where an empty state may stand alone. */
export type PanelStatus = LoadingStatus | FailedStatus | EmptyStatus | RefusedStatus | WaitsStatus | ReadyStatus;
/** A whole panel's state: an empty panel always offers a next step (designer, #1000). */
export type WholePanelStatus = LoadingStatus | FailedStatus | (EmptyStatus & { next: NextStep }) | RefusedStatus | ReadyStatus;

export type PanelSize = "panel" | "inline" | "row";

type Props = {
  testId?: string;
  className?: string;
  /** Drawn only when the status is ready. */
  children?: ReactNode;
} & ({ size?: "panel"; status: WholePanelStatus } | { size: "inline" | "row"; status: PanelStatus });

/** "12 s", then "1 min 5 s" past a minute. */
export function formatElapsed(seconds: number): string {
  if (seconds < 60) return `${seconds} s`;
  const min = Math.floor(seconds / 60);
  const s = seconds % 60;
  return s === 0 ? `${min} min` : `${min} min ${s} s`;
}

/** Whole seconds since the component mounted, ticking once a second. */
export function useSecondsSince(): number {
  const [start] = useState(() => Date.now());
  const [now, setNow] = useState(start);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1_000);
    return () => window.clearInterval(timer);
  }, []);
  return Math.floor((now - start) / 1_000);
}

const PLACE: Record<PanelSize, string> = {
  panel: "flex flex-1 flex-col items-center justify-center gap-2 p-8 text-center text-[13px]",
  inline: "flex flex-wrap items-center gap-2 text-[12px]",
  row: "flex flex-col items-center justify-center gap-2 px-3 py-10 text-center text-[12px]",
};

export function PanelState({ status, size = "panel", testId, className = "", children }: Props) {
  if (status.kind === "ready") return <>{children}</>;
  const place = `${PLACE[size]} ${className}`;
  const common = { "data-testid": testId, "data-state": status.kind, "data-size": size };
  switch (status.kind) {
    case "loading":
      return <Loading status={status} place={place} common={common} />;
    case "failed": {
      const detail = status.error == null ? "" : errorText(status.error, "");
      return (
        <div role="alert" {...common} className={`${place} text-danger`}>
          <span className="min-w-0 [overflow-wrap:anywhere]">
            Couldn&apos;t {status.verb ?? "load"} {status.what}.{detail ? ` ${detail}` : ""}
          </span>
          <TryAgainButton onClick={status.onRetry} retrying={status.retrying} />
        </div>
      );
    }
    case "empty":
      return (
        <div {...common} className={`${place} text-ink-muted`}>
          <span>{status.text}</span>
          {status.next ? <NextStepControl next={status.next} /> : null}
        </div>
      );
    case "refused":
      return (
        <div role="status" {...common} className={place}>
          <div className="rounded border border-warn/40 bg-warn-soft px-3 py-2 text-warn [overflow-wrap:anywhere]">
            <p>{status.message.trim() || READ_REFUSAL_FALLBACK}</p>
            {status.next ? <p className="mt-1">{status.next}</p> : null}
          </div>
        </div>
      );
    case "waits":
      return (
        <div role="status" {...common} className={place}>
          <p className={`${PROBLEM_LOOK} [overflow-wrap:anywhere]`}>{status.message}</p>
        </div>
      );
  }
}

function Loading({
  status,
  place,
  common,
}: {
  status: LoadingStatus;
  place: string;
  common: Record<string, string | undefined>;
}) {
  const seconds = useSecondsSince();
  const slow = status.elapsed !== false && seconds * 1_000 >= SLOW_REQUEST_MS;
  const long = seconds * 1_000 >= LONG_WAIT_MS;
  return (
    <div role="status" aria-live="polite" {...common} className={`${place} text-ink-muted`}>
      <span className="h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-accent border-t-transparent" aria-hidden="true" />
      <span>
        <span className="text-ink">Loading {status.what}…</span>
        {slow ? (
          <span className="block text-[11px] text-ink-muted">
            {status.waitingOn ? `Waiting for ${status.waitingOn}. ` : ""}
            <span className="tabular-nums">{formatElapsed(seconds)}</span>
            {long ? ` ${LONG_WAIT}` : ""}
          </span>
        ) : long ? (
          <span className="block text-[11px] text-ink-muted">{LONG_WAIT}</span>
        ) : null}
      </span>
      {long && status.onRetry ? <TryAgainButton onClick={status.onRetry} /> : null}
    </div>
  );
}

function NextStepControl({ next }: { next: NextStep }) {
  if (next.to) {
    return (
      <Link to={next.to} onClick={next.onClick} className="text-accent hover:underline">
        {next.label}
      </Link>
    );
  }
  return (
    <Button type="button" size="sm" variant="outline" onClick={next.onClick}>
      {next.label}
    </Button>
  );
}

/** The one "Updating…" badge, for a refetch with data already on screen (#1000). */
export function UpdatingBadge({ active, className = "" }: { active: boolean; className?: string }) {
  if (!active) return null;
  return (
    <span
      role="status"
      aria-live="polite"
      className={`inline-flex items-center gap-1 rounded-full border border-line bg-surface-raised px-2 py-0.5 text-[11px] text-ink-muted ${className}`}
    >
      <span className="h-2.5 w-2.5 animate-spin rounded-full border-2 border-accent border-t-transparent" aria-hidden="true" />
      Updating…
    </span>
  );
}

/** The parts of a TanStack query `panelStatus` reads. */
export type QueryState<T> = {
  isPending: boolean;
  isFetching: boolean;
  error: unknown;
  data: T | undefined;
  refetch: () => unknown;
};

/**
 * A query's first-load state as a panel state. An error with a served code is refused, any other
 * error failed (`refusalOf`). With data, `refused` maps an answer that refuses as data (such as
 * `usable: false`), `empty` an empty answer; anything else is ready, including a failed refetch
 * of data already on screen.
 */
export function panelStatus<T, E extends Omit<EmptyStatus, "kind"> = Omit<EmptyStatus, "kind">>(
  query: QueryState<T>,
  opts: {
    what: string;
    waitingOn?: string;
    empty?: (data: T) => E | null;
    refused?: (data: T) => Refusal | null;
  },
): LoadingStatus | FailedStatus | RefusedStatus | ReadyStatus | ({ kind: "empty" } & E) {
  const retry = () => void query.refetch();
  if (query.data !== undefined) {
    const refusal = opts.refused?.(query.data);
    if (refusal) return { kind: "refused", ...refusal };
    const empty = opts.empty?.(query.data);
    if (empty) return { kind: "empty", ...empty };
    return { kind: "ready" };
  }
  if (query.error != null) {
    const refusal = refusalOf(query.error);
    if (refusal) return { kind: "refused", ...refusal };
    return { kind: "failed", what: opts.what, error: query.error, onRetry: retry, retrying: query.isFetching };
  }
  return {
    kind: "loading",
    what: opts.what,
    ...(opts.waitingOn ? { waitingOn: opts.waitingOn } : {}),
    onRetry: retry,
  };
}
