import type { ReactNode } from "react";

import { PanelState } from "../PanelState";
import { RunFactsProgress } from "./RunFactsProgress";
import type { useRunFactsPages } from "./useRunFactsPages";
import { formatDate } from "../../lib/format";
import { skipReasonWords } from "../../lib/skipReasonWords";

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
      <PanelState
        size="inline"
        testId={`${testId}-pending`}
        status={{ kind: "loading", what: `the run's ${slot} record`, onRetry: () => void query.refetch() }}
      />
    );
  }
  if (query.isError && !query.data) {
    return (
      <PanelState
        size="inline"
        testId={`${testId}-error`}
        status={{ kind: "failed", what: `the run's ${slot} record`, error: query.error, retrying: query.isFetching, onRetry: () => void query.refetch() }}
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
        <PanelState size="inline" status={{ kind: "failed", what: "the next sessions", error: facts.query.error, onRetry: () => void facts.query.fetchNextPage() }} />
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
      <button type="button" className="text-accent hover:underline" onClick={() => onPick(session)}>
        {formatDate(session)}
      </button>
      {skipped != null ? (
        <>
          {" "}
          <span data-testid="session-skipped" className="text-ink-muted">
            skipped: {skipReasonWords(skipped, "backtest")}
          </span>
        </>
      ) : null}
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
      aria-label={`${slot} on ${formatDate(row.session)}`}
      className="space-y-2 rounded border border-line bg-surface px-3 py-2 text-[12px]"
    >
      <h4 className="text-[12px] font-semibold text-heading">
        {slot} on {formatDate(row.session)}
        {row.data_through ? <span className="font-normal text-ink-muted"> · data through {formatDate(row.data_through)}</span> : null}
      </h4>
      {row.skipped != null ? (
        <p className="text-ink-muted">The session decided nothing: {skipReasonWords(row.skipped, "backtest")}.</p>
      ) : (
        children
      )}
    </section>
  );
}
