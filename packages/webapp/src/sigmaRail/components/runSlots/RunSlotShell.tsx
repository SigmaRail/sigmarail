import type { ReactNode } from "react";

import { RequestError, RequestPending } from "../RequestState";
import { RunFactsProgress } from "./RunFactsProgress";
import type { useRunFactsPages } from "./useRunFactsPages";

/**
 * The states every run slot tab shares (#330, #418): loading, a failed first page, which
 * sessions are loaded with the next page on request, a failed next page, and a failed run.
 */
export function RunSlotShell({
  facts,
  slot,
  testId,
  children,
}: {
  facts: ReturnType<typeof useRunFactsPages>;
  slot: string;
  testId: string;
  children: ReactNode;
}) {
  const { query, rows } = facts;
  if (query.isPending) {
    return (
      <RequestPending
        testId={`${testId}-pending`}
        label={`Loading the run's ${slot} record…`}
        slowLabel="Still reading the run's record; long runs take a while."
      />
    );
  }
  if (query.isError && !query.data) {
    return (
      <RequestError
        testId={`${testId}-error`}
        what={`Could not load the run's ${slot} record`}
        error={query.error}
        retrying={query.isFetching}
        onRetry={() => void query.refetch()}
      />
    );
  }
  return (
    <section data-testid={testId} aria-label={slot} className="space-y-3 text-[12px]">
      <RunFactsProgress
        loaded={rows.length}
        total={facts.sessionsTotal}
        from={facts.loadedFrom}
        to={facts.loadedTo}
        hasNext={Boolean(query.hasNextPage)}
        loadingNext={query.isFetchingNextPage}
        onNext={() => void query.fetchNextPage()}
      />
      {facts.query.isFetchNextPageError ? (
        <RequestError what="Could not load the next sessions" error={facts.query.error} onRetry={() => void facts.query.fetchNextPage()} />
      ) : null}
      {facts.failure ? (
        <p role="alert" className="text-danger">
          The run failed: {String(facts.failure.message ?? facts.failure.error ?? "see the run log")}.
        </p>
      ) : null}
      {children}
    </section>
  );
}

export const cell = "px-2 py-1 text-right tabular-nums";

/** A session cell that picks the session for its details. */
export function SessionCell({ session, skipped, onPick }: { session: string; skipped: string | null; onPick: (s: string) => void }) {
  return (
    <th scope="row" className="px-2 py-1 text-left font-normal">
      <button type="button" className="font-mono text-accent hover:underline" onClick={() => onPick(session)}>
        {session}
      </button>
      {skipped ? <span className="ml-1 text-ink-muted">skipped</span> : null}
    </th>
  );
}

/** The heading and skipped note of a picked session. */
export function SessionDetail({
  testId,
  slot,
  row,
  children,
}: {
  testId: string;
  slot: string;
  row: { session: string; data_through?: string | null; skipped?: string | null };
  children: ReactNode;
}) {
  return (
    <section
      data-testid={testId}
      aria-label={`${slot} on ${row.session}`}
      className="space-y-2 rounded border border-line bg-surface px-3 py-2 text-[12px]"
    >
      <h4 className="text-[12px] font-semibold text-ink">
        {slot} on {row.session}
        {row.data_through ? <span className="font-normal text-ink-muted"> · data through {row.data_through}</span> : null}
      </h4>
      {row.skipped ? <p className="text-ink-muted">The session decided nothing: {row.skipped}.</p> : children}
    </section>
  );
}

/** A comma-separated list of tickers, or a word when there are none. */
export function Tickers({ symbols, none = "none" }: { symbols: string[]; none?: string }) {
  return symbols.length ? <span className="font-mono">{symbols.join(", ")}</span> : <span className="text-ink-muted">{none}</span>;
}
