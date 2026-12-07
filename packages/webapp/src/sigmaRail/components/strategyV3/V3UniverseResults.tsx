/**
 * What the version 3 Universe query returns (issue #193): members over time with the sector
 * mix, the sector summary of one session, and that session's rows with the query's fields.
 *
 * The backend runs the query through the statement a run's capture executes, so these are the
 * rows a run would capture, before the Universe rules. The workbench's membership chart, sector
 * table and ticker table are reused unchanged.
 */

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import type { ChartOrigin } from "../../routes";
import { fetchAsOfRange } from "../../api/screens";
import { fetchV3UniverseHistory, fetchV3UniverseMembers } from "../../api/strategyV3";
import { useDebouncedValue } from "../../lib/useDebouncedValue";
import type { OrderDirection } from "../../types";
import { MembershipAsOfTable } from "../MembershipWorkbench";
import { MembershipOverTime } from "../workbench/MembershipOverTime";
import { ScreenerMembershipHistory } from "../workbench/ScreenerMembershipHistory";
import {
  UniverseSectorSummaryTable,
  formatRating,
  sectorSummariesFromServer,
} from "../workbench/UniverseSectorSummaryTable";
import { errorText as plainErrorText } from "../RequestState";
import { formatValue } from "./v3Format";
import { V3TickerQuickLook } from "./V3TickerQuickLook";
import { V3UniverseFunnel } from "./V3UniverseFunnel";
import type { V3Document } from "./v3Document";

const PAGE = 25;

/** Plain error text; a 400's message is the server's `detail`, naming the document's first problem. */
function errorText(error: unknown): string {
  return plainErrorText(error, "The preview failed.");
}

function compareValues(left: unknown, right: unknown): number {
  if (left == null && right == null) return 0;
  if (left == null) return 1;
  if (right == null) return -1;
  if (typeof left === "number" && typeof right === "number") return left - right;
  return String(left).localeCompare(String(right));
}

export function V3UniverseResults({
  doc,
  chartOrigin = null,
}: {
  doc: V3Document;
  /** The saved strategy each ticker's chart link names as its origin (issue #473). */
  chartOrigin?: ChartOrigin | null;
}) {
  // Only the query and the parameters change the results; edits elsewhere don't refetch.
  const queryKey = useDebouncedValue(JSON.stringify({ query: doc.universe.query, params: doc.params, defs: doc.defs }), 500);
  // The document as of the debounced key, so a request always matches its key.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const requestDoc = useMemo(() => doc, [queryKey]);
  const hasQuery = Boolean(doc.universe.query);

  const datesQuery = useQuery({
    queryKey: ["as-of-range-compose"],
    queryFn: () => fetchAsOfRange(10000),
    staleTime: 5 * 60_000,
  });
  const latest = datesQuery.data?.[0] ?? "";

  const [pinnedDate, setPinnedDate] = useState<string | null>(null);
  const [sortField, setSortField] = useState("");
  const [sortDir, setSortDir] = useState<OrderDirection>("desc");
  const [visible, setVisible] = useState(PAGE);
  // #240: the row selected below is charted above; the first row until one is picked.
  const [selectedTicker, setSelectedTicker] = useState<string | null>(null);
  const [reviewTicker, setReviewTicker] = useState<string | null>(null);
  const asOf = pinnedDate ?? latest;

  useEffect(() => setVisible(PAGE), [asOf, queryKey, sortField, sortDir]);

  const membersQuery = useQuery({
    queryKey: ["v3-universe-members", queryKey, asOf],
    queryFn: () => fetchV3UniverseMembers(requestDoc, asOf),
    enabled: hasQuery && Boolean(asOf),
    staleTime: 60_000,
    placeholderData: keepPreviousData,
    retry: false,
  });
  const members = membersQuery.data;

  // The funnel counts the session the rows are for: a picked date with no session (a weekend,
  // say) shows the last session before it, as the rows do. Until the rows for this date arrive,
  // the funnel waits; if they fail, it counts the picked date.
  const membersForDate = members && members.requested_as_of === asOf ? members : null;
  const funnelDate = membersForDate?.as_of ? membersForDate.as_of : membersQuery.isError ? asOf : null;
  // While the rows for a new date load, the funnel keeps showing the last date it counted.
  const lastFunnelDate = useRef<string | null>(null);
  if (funnelDate) lastFunnelDate.current = funnelDate;
  const shownFunnelDate = funnelDate ?? lastFunnelDate.current;
  const noSession = Boolean(membersForDate && !membersForDate.as_of);

  const rows = useMemo(() => {
    const all = members?.rows ?? [];
    if (!sortField) return all;
    const direction = sortDir === "asc" ? 1 : -1;
    return [...all].sort((a, b) => compareValues(a[sortField], b[sortField]) * direction);
  }, [members, sortField, sortDir]);
  const sectors = useMemo(
    () => (members?.sectors ? sectorSummariesFromServer(members.sectors) : []),
    [members],
  );

  const resultTickers = useMemo(
    () => rows.map((r) => String(r.ticker ?? "").trim().toUpperCase()).filter(Boolean),
    [rows],
  );
  const firstTicker = rows.length ? String(rows[0]!.ticker ?? "").trim().toUpperCase() || null : null;
  const chartTicker = selectedTicker ?? firstTicker;

  if (!hasQuery) return null;

  const rsMedian = members?.sectors?.universe.rs_rating?.median;
  const shown = rows.slice(0, visible);

  return (
    <section aria-label="Universe results" className="min-w-0 space-y-3" data-testid="v3-universe-results">
      <div className="space-y-0.5">
        <h3 className="text-xs font-semibold">Query results</h3>
        <p className="text-[11px] text-muted-foreground">
          The rows this query returns, as a run captures them, before the Universe rules.
        </p>
      </div>

      <ScreenerMembershipHistory>
        {latest ? (
          <MembershipOverTime
            asOf={latest}
            fetchRange={(window) => fetchV3UniverseHistory(requestDoc, window)}
            rangeKey={queryKey}
            height={120}
            showSectorComposition
            onPickDate={(date) => setPinnedDate(date)}
            priceTicker={chartTicker}
            onOpenTicker={(picked) => setReviewTicker(picked.trim().toUpperCase())}
            markDate={members?.as_of ?? null}
          />
        ) : (
          <p className="font-mono text-[10px] text-ink-faint">
            {datesQuery.isError ? "Could not load market dates." : "Loading market dates…"}
          </p>
        )}
      </ScreenerMembershipHistory>

      <label className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
        Date
        <input
          type="date"
          aria-label="Results date"
          className="rounded border border-border bg-background px-1.5 py-0.5 font-mono text-[11px] text-foreground"
          value={asOf}
          max={latest || undefined}
          onChange={(event) => setPinnedDate(event.target.value || null)}
        />
        <span>Funnel and results are for this date; pick one here or on the chart.</span>
      </label>

      {noSession ? (
        <p data-testid="v3-universe-funnel-no-session" className="text-[11px] text-muted-foreground">
          No screener session on or before {asOf}, so there is no funnel to count.
        </p>
      ) : shownFunnelDate ? (
        <V3UniverseFunnel doc={requestDoc} docKey={queryKey} asOf={shownFunnelDate} />
      ) : null}

      {membersQuery.error ? (
        <p role="alert" className="rounded border border-danger/30 bg-danger-soft px-3 py-2 text-[11px] text-danger">
          {errorText(membersQuery.error)}
        </p>
      ) : null}

      {sectors.length > 0 && members?.sectors ? (
        <UniverseSectorSummaryTable
          sectors={sectors}
          rankLabel="Largest first"
          caption={`As of ${members.sectors.as_of}${
            members.requested_as_of !== members.sectors.as_of
              ? ` (the latest screener session on or before ${members.requested_as_of})` : ""
          } · Share of ${members.sectors.count.toLocaleString()} members${
            rsMedian != null ? ` · RS median ${formatRating(rsMedian)}` : ""}`}
        />
      ) : null}

      <div className="min-w-0 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2 text-[11px] text-muted-foreground">
          <span>
            {membersQuery.isLoading
              ? "Loading…"
              : `${(members?.count ?? 0).toLocaleString()} matches`}
            {members?.as_of ? ` · ${members.as_of}` : ""}
            {pinnedDate ? " (picked)" : ""}
            {membersQuery.isFetching && !membersQuery.isLoading ? " · updating…" : ""}
          </span>
          {pinnedDate ? (
            <Button
              type="button"
              variant="link"
              size="sm"
              className="h-auto p-0 text-[11px]"
              onClick={() => setPinnedDate(null)}
            >
              Back to latest
            </Button>
          ) : null}
        </div>
        {members && members.requested_as_of !== members.as_of && members.as_of ? (
          <p className="font-mono text-[10px] text-muted-foreground">
            No session on {members.requested_as_of}; showing {members.as_of}.
          </p>
        ) : null}
        <div data-testid="v3-universe-rows" className="min-w-0">
          <MembershipAsOfTable
            columns={members?.fields ?? []}
            rows={shown}
            sortField={sortField}
            sortDir={sortDir}
            sortableCols={new Set(members?.fields ?? [])}
            selectedTicker={chartTicker}
            onSelectTicker={(picked) => {
              // A click charts the ticker above and opens the quick look over the builder (#474).
              const ticker = picked.trim().toUpperCase();
              setSelectedTicker(ticker);
              setReviewTicker(ticker);
            }}
            onSort={(column) => {
              if (column === sortField) setSortDir((dir) => (dir === "asc" ? "desc" : "asc"));
              else {
                setSortField(column);
                setSortDir(column === "ticker" ? "asc" : "desc");
              }
            }}
            formatCell={(_, value) => formatValue(value)}
            loading={membersQuery.isLoading}
            density="compact"
            scrollMode="page"
            hint="Select a ticker to chart it above. Rows are in the query's order until you sort."
            tickerLink={{ asOf: members?.as_of ?? asOf, from: chartOrigin }}
          />
        </div>
        {visible < rows.length ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-8 w-full"
            onClick={() => setVisible((n) => n + PAGE)}
          >
            Show more · {rows.length - shown.length} remaining
          </Button>
        ) : null}
      </div>

      {reviewTicker ? (
        <V3TickerQuickLook
          ticker={reviewTicker}
          asOf={members?.as_of ?? asOf}
          tickers={resultTickers}
          row={rows.find((r) => String(r.ticker ?? "").trim().toUpperCase() === reviewTicker) ?? null}
          fields={members?.fields ?? []}
          chartOrigin={chartOrigin}
          onStep={(next) => {
            setReviewTicker(next);
            setSelectedTicker(next);
          }}
          onClose={() => setReviewTicker(null)}
        />
      ) : null}
    </section>
  );
}
