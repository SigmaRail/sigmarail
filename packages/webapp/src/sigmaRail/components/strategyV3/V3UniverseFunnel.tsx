import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { fetchUniverseFunnel, type UniverseFunnel, type UniverseFunnelLine } from "../../api/universeFunnel";
import { RequestError, RequestPending } from "../RequestState";
import type { V3Document } from "./v3Document";

const count = (n: number) => n.toLocaleString("en-US");

/** "412 matched, limit keeps 50", or "412 matched" when the limit cuts nothing. */
export function describeMatched(funnel: Pick<UniverseFunnel, "matched" | "limit">): string {
  if (funnel.limit != null && funnel.matched > funnel.limit) {
    return `${count(funnel.matched)} matched, limit keeps ${count(funnel.limit)}`;
  }
  return `${count(funnel.matched)} matched`;
}

function FunnelLine({ line }: { line: UniverseFunnelLine }) {
  return (
    <li data-funnel-line={line.path} className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 py-1.5">
      <span className="min-w-0 font-mono text-[11px] text-ink [overflow-wrap:anywhere]">{line.text}</span>
      <span className="flex flex-wrap items-baseline gap-x-3 text-[11px] tabular-nums text-ink-muted">
        <span>
          <span className="font-semibold text-ink">{count(line.after)}</span> remain
        </span>
        {line.redundant ? (
          <span className="rounded bg-warn-soft px-1.5 text-warn">removes no tickers</span>
        ) : (
          <span>removes {count(line.removes_alone)} alone</span>
        )}
        {line.unknown > 0 ? <span>{count(line.unknown)} unknown (no data)</span> : null}
      </span>
    </li>
  );
}

function useFunnelQuery(doc: V3Document, docKey: string, asOf: string) {
  return useQuery({
    queryKey: ["v3-universe-funnel", docKey, asOf],
    // A newer date or edit cancels the scan for the old one.
    queryFn: ({ signal }) => fetchUniverseFunnel(doc, asOf, signal),
    enabled: Boolean(doc.universe.query && asOf),
    staleTime: 60_000,
    placeholderData: keepPreviousData,
    retry: false,
  });
}

/**
 * The funnel's one line at the top of the result table (#750): "412 matched, limit keeps 50".
 * It counts the query only; membership after the rules is not claimed here.
 */
export function V3UniverseFunnelLine({ doc, docKey, asOf }: { doc: V3Document; docKey: string; asOf: string }) {
  const funnelQuery = useFunnelQuery(doc, docKey, asOf);
  const funnel = funnelQuery.data;
  if (!funnel) {
    return (
      <span data-testid="v3-universe-funnel-line" className="text-ink-muted">
        {funnelQuery.isError ? "Could not count the funnel" : "Counting…"}
      </span>
    );
  }
  return (
    <span data-testid="v3-universe-funnel-line" className="font-semibold text-ink">
      {describeMatched(funnel)}
    </span>
  );
}

/**
 * The Universe funnel on one date (#506): tickers scanned, then each condition of the query's
 * top-level `all` with how many remain after it, how many it alone removes and how many had no
 * data, then what the limit keeps. Counted by the live reader from #272 for the document as it
 * is now, so an edit refreshes it without a backtest.
 */
export function V3UniverseFunnel({
  doc,
  docKey,
  asOf,
}: {
  /** The document to count, as of `docKey`. */
  doc: V3Document;
  /** Changes whenever the query or parameters change. */
  docKey: string;
  asOf: string;
}) {
  const funnelQuery = useFunnelQuery(doc, docKey, asOf);
  const funnel = funnelQuery.data;

  return (
    <section aria-label="Universe funnel" data-testid="v3-universe-funnel" className="min-w-0 space-y-1">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-xs font-semibold">Funnel{funnel ? ` on ${funnel.as_of}` : ""}</h3>
        {funnelQuery.isFetching && funnel ? <span className="text-[10px] text-ink-faint">updating…</span> : null}
      </div>
      {funnelQuery.isError ? (
        <RequestError
          testId="v3-universe-funnel-error"
          what="Could not count the funnel"
          error={funnelQuery.error}
          retrying={funnelQuery.isFetching}
          onRetry={() => void funnelQuery.refetch()}
        />
      ) : null}
      {!funnel && funnelQuery.isPending && !funnelQuery.isError ? (
        <RequestPending
          testId="v3-universe-funnel-pending"
          label="Counting the funnel…"
          slowLabel="The funnel scan is slow. It stops at the screen time limit and says so."
        />
      ) : null}
      {funnel && !funnelQuery.isError ? (
        <div className="rounded border border-line bg-surface px-3 py-1.5">
          <p className="border-b border-line/60 py-1 text-[11px] text-ink-muted">
            <span className="font-semibold tabular-nums text-ink">{count(funnel.rows_scanned)}</span> tickers scanned
          </p>
          {funnel.lines.length ? (
            <ol className="divide-y divide-line/60">
              {funnel.lines.map((line) => (
                <FunnelLine key={line.path} line={line} />
              ))}
            </ol>
          ) : (
            <p className="py-1.5 text-[11px] text-ink-muted">The query has no conditions: every scanned ticker matches.</p>
          )}
          <p data-testid="v3-universe-funnel-matched" className="border-t border-line/60 py-1 text-[11px] font-semibold text-ink">
            {describeMatched(funnel)}
          </p>
          {funnel.lines.length > 1 ? (
            <p data-testid="v3-universe-funnel-note" className="py-1 text-[10px] text-ink-muted">
              “Removes alone” counts the tickers that only this condition rules out, with every other condition in place, so
              it can change when another condition changes, even one that removes none.
            </p>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
