/**
 * What the version 3 Universe query returns, under the rules on the Universe page (#193, #810,
 * #750): the membership chart over time (query rows, with the sector mix; a click picks the
 * session), the sector table for that session (a sector filters the rows), then the result
 * table with the funnel line on top.
 *
 * The backend runs the query through the statement a run's capture executes, so these are the
 * rows a run would capture. Members after the Universe rules come from the preview of the
 * document as edited (ADR 0097, #812); when it is refused, from the latest run of the saved
 * revision, saying why.
 */

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { cn } from "../../lib/utils";
import type { ChartOrigin } from "../../routes";
import { AS_OF_RANGE_QUERY } from "../../lib/asOfRangeQuery";
import { fetchV3UniverseHistory, fetchV3UniverseMembers } from "../../api/strategyV3";
import { fetchConditionCounts, membershipFromCounts } from "../../api/conditionCounts";
import { paramValues, useConditionPeriod } from "./V3ConditionCharts";
import { useDebouncedValue } from "../../lib/useDebouncedValue";
import type { OrderDirection } from "../../types";
import { MembershipAsOfTable, MembershipTickerInspect } from "../MembershipWorkbench";
import { ScreenerMembershipHistory } from "../workbench/ScreenerMembershipHistory";
import { cardFields, ResultsViewSwitch, ScreenCards, type ResultsView } from "../workbench/ScreenCards";
import { MembershipOverTime } from "../workbench/MembershipOverTime";
import {
  UNKNOWN_SECTOR,
  UniverseSectorSummaryTable,
  formatRating,
  sectorSummariesFromServer,
} from "../workbench/UniverseSectorSummaryTable";
import { errorText as plainErrorText } from "../RequestState";
import { PanelState, panelStatus, UpdatingBadge, type PanelStatus } from "../PanelState";
import { formatDate, formatDateRange, formatNumber } from "../../lib/format";
import {
  fetchUniverseAfterRules,
  isRefused,
  outcomeWords,
  type AfterRulesPreview,
  type AfterRulesRefusal,
} from "../../api/universeAfterRules";
import { formatValue } from "./v3Format";
import { V3TickerQuickLook } from "./V3TickerQuickLook";
import {
  countKey,
  resultsKey,
  SESSION_PICKER_ID,
  usePublishFunnelTarget,
  useQueryCheck,
  V3UniverseFunnelLine,
} from "./V3UniverseFunnel";
import type { V3Authoring, V3Document } from "./v3Document";
import { fallbackDescription, useExprView } from "./V3ExprView";
import { hasEmptySortKey, isLookBack, placeShows, withoutEmptySortKeys, type PlaceShows, type QueryPlace } from "./LookBackProblems";
import { useQueryColumns, type QueryFields } from "./V3QueryColumns";
import { useMatchingRun, useRunMemberCounts, useRunUniverseSession, type RowVerdict, type SavedRevision } from "./v3UniverseRun";

const PAGE = 25;

/** Plain error text; a 400's message is the server's `detail`, naming the document's first problem. */
function errorText(error: unknown): string {
  return plainErrorText(error, "The preview failed.");
}

/** After-rules columns of the result table (#750, #812); spaced names no query field can have. */
const INCLUDED = "Included";
const OUTCOME = "Outcome";

/** Included, and the outcome in the words of ADR 0097 rule 4: no "deciding rule". */
function withVerdict(row: Record<string, unknown>, verdict: RowVerdict | undefined, labelOf: (id: string) => string | undefined) {
  return {
    ...row,
    [INCLUDED]: verdict ? verdict.included : null,
    [OUTCOME]: verdict ? outcomeWords(verdict.matched, labelOf) : null,
  };
}

/** "3 Jun 2026" for an ISO date, as every Studio page writes dates (#1003); the text itself when it isn't one. */
export function longDate(iso: string): string {
  return /^\d{4}-\d{2}-\d{2}$/.test(iso) ? formatDate(iso) : iso;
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
  savedRevision = null,
  authoring = null,
  onFieldsChange = null,
  session: pageSession = null,
  afterRules: showAfterRules = true,
  membershipStorageKey = null,
  view: resultsView = "list",
  onViewChange = null,
  emptyText = null,
  stockReview = false,
  sectorTable = true,
}: {
  /** The sector table for the session; the Screener shows the sector mix in membership history instead. */
  sectorTable?: boolean;
  /**
   * The page's one date control (the Screener, #1142): it picks the session the rows, the counts
   * and the chart show, and this section shows no date input of its own. Null: the section's own.
   */
  session?: { value: string | null; pick: (date: string | null) => void } | null;
  /** Members after the Universe rules; off for a query with no rules (a screen). */
  afterRules?: boolean;
  /** Membership over time folds away, closed at first, and the person's choice is kept under this key. */
  membershipStorageKey?: string | null;
  /** The rows as a list or as the Screener's chart cards: the same rows in the same order (#1142, #1197). */
  view?: ResultsView;
  /** With it, the List / Chart grid switch ends the results heading line (Universe, #1197); the Screener has its own. */
  onViewChange?: ((view: ResultsView) => void) | null;
  /** Said when the query keeps no rows on the session, e.g. which counts to read. */
  emptyText?: ((session: string) => string) | null;
  /** The picked row's price under the membership chart, with its stock review. */
  stockReview?: boolean;
  doc: V3Document;
  /** The editor's authoring data; with `onFieldsChange`, the table's columns edit the query (#833). */
  authoring?: V3Authoring | null;
  /** Sets the query's returned fields (`universe.query.fields`). */
  onFieldsChange?: ((fields: QueryFields) => void) | null;
  /** The saved strategy each ticker's chart link names as its origin (issue #473). */
  chartOrigin?: ChartOrigin | null;
  /** The saved revision shown, with no unsaved edits; its latest run shows members after the rules (#750). */
  savedRevision?: SavedRevision | null;
}) {
  // Only the query and the parameters change the results; edits elsewhere don't refetch.
  const chartsPeriod = useConditionPeriod();
  const liveKey = resultsKey(doc);
  const queryKey = useDebouncedValue(liveKey, 500);
  // The document as of the debounced key, so a request always matches its key.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const requestDoc = useMemo(() => doc, [queryKey]);
  // The funnel counts what `countKey` names only: a column edit doesn't rerun its scan (#834 review).
  const query = doc.universe.query;
  const funnelKey = useDebouncedValue(countKey(doc), 500);
  // The count is asked for the query without its empty sort keys, which its key leaves out too:
  // removing an empty key then leaves a target that can be asked (#1409).
  const funnelDoc = useMemo(
    () => (doc.universe.query ? { ...doc, universe: { ...doc.universe, query: withoutEmptySortKeys(doc.universe.query) } } : doc),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [funnelKey],
  );
  const hasQuery = Boolean(doc.universe.query);

  const datesQuery = useQuery({
    ...AS_OF_RANGE_QUERY,
  });
  const latest = datesQuery.data?.[0] ?? "";

  const [ownPinnedDate, setOwnPinnedDate] = useState<string | null>(null);
  const pinnedDate = pageSession ? pageSession.value : ownPinnedDate;
  const setPinnedDate = pageSession ? pageSession.pick : setOwnPinnedDate;
  const [stockTicker, setStockTicker] = useState<string | null>(null);
  const [sortField, setSortField] = useState("");
  const [sortDir, setSortDir] = useState<OrderDirection>("desc");
  const [visible, setVisible] = useState(PAGE);
  const [selectedTicker, setSelectedTicker] = useState<string | null>(null);
  const [reviewTicker, setReviewTicker] = useState<string | null>(null);
  const asOf = pinnedDate ?? latest;

  useEffect(() => setVisible(PAGE), [asOf, queryKey, sortField, sortDir]);

  const membersQuery = useQuery({
    queryKey: ["v3-universe-members", queryKey, asOf],
    queryFn: () => fetchV3UniverseMembers(requestDoc, asOf),
    // An empty sort key is refused whole, so nothing is asked while the query has one.
    enabled: hasQuery && Boolean(asOf) && !hasEmptySortKey(requestDoc.universe.query) && !hasEmptySortKey(query),
    staleTime: 60_000,
    placeholderData: keepPreviousData,
    retry: false,
  });
  // The rows' first-load state (#1000). A failed load shows the failure, never the last date's rows.
  const check = useQueryCheck();
  // The requests follow the query on screen once typing settles; until then theirs is a query before the edit.
  const asked = queryKey === liveKey;
  // Between filling in an empty sort key and the request that follows, the settled query still has the empty key.
  const notYetAsked = hasEmptySortKey(requestDoc.universe.query);
  const shows = (place: QueryPlace, error: unknown): PlaceShows => {
    const shown = placeShows(place, { query, asked, error, check });
    return shown.kind === "own" && notYetAsked ? { kind: "loading" } : shown;
  };
  const rowsShow = shows("rows", membersQuery.isError ? membersQuery.error : null);
  let membersStatus: PanelStatus;
  if (!hasQuery || !asOf) membersStatus = { kind: "ready" };
  else if (rowsShow.kind === "waits") membersStatus = rowsShow;
  else if (rowsShow.kind === "loading") membersStatus = { kind: "loading", what: "the query's rows" };
  else membersStatus = panelStatus(membersQuery.isError ? { ...membersQuery, data: undefined } : membersQuery, { what: "the query's rows" });
  // The rows, and all that is drawn from them below: the sectors, the session they are for, the
  // outcomes and members after the rules, and "Show more". They are the last answer only while the
  // rows show their own results (an ordinary refetch keeps it, marked as updating). While the rows
  // are loading, waiting or failed, the last answer is another query's or session's, so none of it shows.
  const members = membersStatus.kind === "ready" ? membersQuery.data : undefined;

  // The funnel counts the session the rows are for: a picked date with no session (a weekend,
  // say) shows the last session before it, as the rows do. Until the rows for this date arrive,
  // the funnel waits; if they fail, it counts the picked date.
  // Which session a date falls on is the calendar's answer, the same for any query, so it is read
  // from the last answer for this date even while the rows wait.
  const answered = membersQuery.data;
  const membersForDate = answered && answered.requested_as_of === asOf ? answered : null;
  // Rows that wait send no request, so they won't say which session the picked date falls on either.
  const funnelDate = membersForDate?.as_of ? membersForDate.as_of : membersQuery.isError || rowsShow.kind === "waits" ? asOf : null;
  // While the rows for a new date load, the funnel keeps showing the last date it counted.
  const lastFunnelDate = useRef<string | null>(null);
  if (funnelDate) lastFunnelDate.current = funnelDate;
  const shownFunnelDate = funnelDate ?? lastFunnelDate.current;
  const noSession = Boolean(membersForDate && !membersForDate.as_of);
  // The query editor shows each condition's counts for this session (#833).
  // Its date is this picker too: the scanned line's date and Results date are one state (#1091).
  usePublishFunnelTarget(funnelDoc, funnelKey, shownFunnelDate && !noSession ? shownFunnelDate : null, {
    value: asOf,
    latest,
    pinned: pinnedDate != null,
    pick: setPinnedDate,
  });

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

  const session = members?.as_of || null;

  // Members after the rules for the document as edited (ADR 0097, #812): one query for the chart's
  // window, with each row's outcome on the session shown. Only the Universe, the parameters,
  // the definitions and the regime change it.
  const previewKey = useDebouncedValue(
    JSON.stringify({ universe: doc.universe, params: doc.params, defs: doc.defs, regime: (doc as { regime?: unknown }).regime ?? null }),
    500,
  );
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const previewDoc = useMemo(() => doc, [previewKey]);
  // In the query now, or still in the one the preview is about to ask for.
  const emptySortKey = hasEmptySortKey(query) || hasEmptySortKey(previewDoc.universe.query);
  const [chartWindow, setChartWindow] = useState<{ start_date: string; end_date: string } | null>(null);
  // The rows' outcomes are asked for on the shown session only when it is inside the chart's
  // window, which the preview requires; otherwise the chart's line still shows.
  const askedSession = answered?.as_of || null;
  const previewAsOf =
    askedSession && chartWindow && chartWindow.start_date <= askedSession && askedSession <= chartWindow.end_date ? askedSession : null;
  const previewQuery = useQuery({
    queryKey: ["v3-universe-after-rules", previewKey, chartWindow?.start_date, chartWindow?.end_date, previewAsOf],
    queryFn: () => fetchUniverseAfterRules(previewDoc, chartWindow!, previewAsOf),
    // An empty sort key is refused whole, so the preview isn't asked while the query has one.
    enabled: showAfterRules && hasQuery && Boolean(chartWindow) && !emptySortKey,
    placeholderData: keepPreviousData,
    staleTime: 60_000,
    retry: false,
  });
  const preview = previewQuery.data && !isRefused(previewQuery.data) ? previewQuery.data : null;
  const refusal = previewQuery.data && isRefused(previewQuery.data) ? previewQuery.data.refused : null;
  const previewError = previewQuery.isError ? errorText(previewQuery.error) : null;

  // The fallback, when the preview is refused or fails: a finished run of exactly this revision (#750).
  const matchingRun = useMatchingRun(showAfterRules ? savedRevision : null).data ?? null;
  const runId = matchingRun?.runId ?? null;
  const runCounts = useRunMemberCounts(runId).data ?? null;
  // The run's decision that read this session's rows (its data date), if the run covers it.
  const runSession = session ? (runCounts?.sessionOf.get(session) ?? null) : null;
  const runVerdicts = useRunUniverseSession(runId, runSession).data ?? null;
  const runAfterRules = useMemo(() => {
    if (!matchingRun || !runCounts?.counts.size) return null;
    const days = [...runCounts.counts.keys()].sort();
    const first = matchingRun.start || days[0]!;
    const last = matchingRun.end || days[days.length - 1]!;
    const covers = formatDateRange(first.slice(0, 10), last.slice(0, 10));
    return {
      counts: runCounts.counts,
      label: `Members after rules (from this version's backtest, ${covers})`,
      outsideLabel: `Members after rules: this version's backtest covers ${covers}; widen the window`,
    };
  }, [matchingRun, runCounts]);
  const previewAfterRules = useMemo(() => {
    if (!preview) return null;
    const label = `Members after rules (preview of the strategy as edited${preview.bucket === "session" ? "" : `, ${preview.series_label}`})`;
    return {
      counts: new Map(preview.points.map((p) => [p.last_session, p.members_after_rules] as const)),
      label,
      outsideLabel: label,
    };
  }, [preview]);
  const afterRules = previewAfterRules ?? runAfterRules;
  const previewVerdicts = useMemo(() => {
    // The preview reads the latest session on or before the date asked for (599d4f64); its rows
    // are this session's when it read this session or was asked for it.
    if (!preview?.members || (preview.members.as_of !== session && preview.members.requested_as_of !== session)) return null;
    return new Map<string, RowVerdict>(
      preview.members.rows.map((r) => [String(r.ticker).trim().toUpperCase(), { included: r.included, matched: r.matched }]),
    );
  }, [preview, session]);
  const verdicts = preview ? previewVerdicts : runVerdicts;
  const fromRun = !preview && Boolean(runAfterRules || runVerdicts);
  // The columns are the query's returned fields, edited in the header (#833).
  const editColumns = useQueryColumns({ doc, authoring, onFields: onFieldsChange });
  const tableColumns = useMemo(() => {
    const fields = editColumns?.columns ?? members?.fields ?? [];
    if (!verdicts) return fields;
    return [...fields, INCLUDED, OUTCOME];
  }, [editColumns?.columns, members, verdicts]);
  // A sort on a column that was removed or renamed falls back to the query's order (#834 review).
  useEffect(() => {
    if (sortField && !tableColumns.includes(sortField)) setSortField("");
  }, [sortField, tableColumns]);
  const view = useExprView();
  const { columnLabels, columnTitles } = useMemo(() => {
    const labels: Record<string, string> = {};
    const titles: Record<string, string> = {};
    for (const [name, expr] of Object.entries(doc.universe.query?.fields ?? {})) {
      const plain = expr.type === "ref" && expr.ns === "row" ? authoring?.fields.find((f) => f.ns === "row" && f.name === expr.field) : undefined;
      if (plain?.title && name !== "ticker") labels[name] = plain.title;
      titles[name] = `${name} = ${view?.descriptions[`universe.query.fields.${name}`] ?? fallbackDescription(expr, view?.fieldTitles, view?.nodeWords)}`;
    }
    return { columnLabels: labels, columnTitles: titles };
  }, [doc.universe.query?.fields, authoring, view?.descriptions]);
  // Outcomes name each rule by its label, as the rule cards do (#812 review).
  const ruleLabels = new Map((doc.universe.rules ?? []).map((r) => [r.id, r.label]));
  const ruleLabel = (id: string) => ruleLabels.get(id);
  const verdictOf = (row: Record<string, unknown>) => verdicts?.get(String(row.ticker ?? "").trim().toUpperCase());
  const runMembers = preview?.members && previewVerdicts
    ? preview.members.count
    : verdicts
      ? [...verdicts.values()].filter((v) => v.included).length
      : null;

  const [sector, setSector] = useState<string | null>(null);
  useEffect(() => setSector(null), [asOf, queryKey]);
  // Each row's sector is the sector table's own: the server's summary names every sector's members
  // (#1207). A row's `sector` field is not read, since the query need not return one.
  const sectorOf = useMemo(() => {
    const by = new Map<string, string>();
    for (const s of members?.sectors?.sectors ?? []) {
      for (const ticker of s.tickers) by.set(ticker.trim().toUpperCase(), s.sector);
    }
    return (r: Record<string, unknown>) => by.get(String(r.ticker ?? "").trim().toUpperCase()) ?? UNKNOWN_SECTOR;
  }, [members]);
  const sectorRows = useMemo(
    () => (sector ? rows.filter((r) => sectorOf(r) === sector) : rows),
    [rows, sector, sectorOf],
  );
  const membersOf = useMemo(() => {
    const by = new Map<string, string[]>();
    for (const r of rows) {
      const key = sectorOf(r);
      const ticker = String(r.ticker ?? "").trim().toUpperCase();
      if (ticker) by.set(key, [...(by.get(key) ?? []), ticker]);
    }
    return (name: string) => by.get(name) ?? [];
  }, [rows, sectorOf]);

  const resultTickers = useMemo(
    () => sectorRows.map((r) => String(r.ticker ?? "").trim().toUpperCase()).filter(Boolean),
    [sectorRows],
  );

  if (!hasQuery) return null;

  const rsMedian = members?.sectors?.universe.rs_rating?.median;
  const shown = sectorRows.slice(0, visible);
  const shownSession = session || (noSession ? null : asOf);

  const sessionHeading = (
    <h3 data-testid="v3-universe-session" className={cn("text-xs font-semibold text-heading", !pageSession && "mr-auto")}>
      {shownSession ? `Query rows on ${longDate(shownSession)}` : "Query rows"}
      {pinnedDate ? <span className="font-normal text-ink-muted"> (picked)</span> : null}
    </h3>
  );
  return (
    <section aria-label="Universe results" className={cn("min-w-0", pageSession ? "space-y-2" : "space-y-4")} data-testid="v3-universe-results">
      {(() => {
        const chart = latest ? (
          <MembershipOverTime
            asOf={latest}
            fetchRange={(window) =>
              // On a page with a charts period, Membership history is that period's members from the
              // condition counts, every session counted (#1143 task 5, #881).
              chartsPeriod && requestDoc.universe.query
                ? fetchConditionCounts(
                    requestDoc.universe.query,
                    { start: window.start_date, end: window.end_date },
                    { params: paramValues(requestDoc.params), defs: requestDoc.defs, groupBy: "sector" },
                  ).then(membershipFromCounts)
                : fetchV3UniverseHistory(requestDoc, window)
            }
            rangeKey={chartsPeriod ? ["condition-counts", queryKey] : queryKey}
            // Until the page's period is known, nothing is asked for (no window of its own first).
            window={
              chartsPeriod
                ? chartsPeriod.period
                  ? { from: chartsPeriod.period.start, to: chartsPeriod.period.end }
                  : { from: "", to: "" }
                : null
            }
            onWindowChoose={chartsPeriod ? (w) => chartsPeriod.choose({ start: w.from, end: w.to }) : undefined}
            height={160}
            showSectorComposition
            onPickDate={(date) => setPinnedDate(date)}
            markDate={members?.as_of ?? null}
            memberLabel="Query rows"
            shows={(error) => shows("membership", error)}
            afterRules={afterRules}
            onWindowChange={setChartWindow}
            priceTicker={stockReview ? (selectedTicker ?? null) : undefined}
            onOpenTicker={stockReview ? setStockTicker : undefined}
          />
        ) : (
          <PanelState size="inline" testId="v3-universe-dates-state" status={panelStatus(datesQuery, { what: "the market dates" })} />
        );
        if (membershipStorageKey) {
          return (
            <div data-testid="v3-universe-membership" className="min-w-0">
              <ScreenerMembershipHistory storageKey={membershipStorageKey}>{chart}</ScreenerMembershipHistory>
            </div>
          );
        }
        return (
          <section aria-label="Membership over time" data-testid="v3-universe-membership" className="min-w-0 space-y-1.5">
            <h3 className="text-xs font-semibold text-heading">Membership over time</h3>
            {chart}
            {/* With an empty sort key no preview is asked for, so an earlier one's note is not about this query (#1436). */}
            {showAfterRules && !emptySortKey ? (
              <AfterRulesNote
                preview={preview}
                refusal={refusal}
                error={previewError}
                fromRun={fromRun}
                updating={previewQuery.isFetching}
              />
            ) : null}
          </section>
        );
      })()}

      {pageSession ? null : (
      <div id={SESSION_PICKER_ID} className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
        {sessionHeading}
        {(
        <label className="inline-flex items-center gap-1.5">
          <span className="sr-only sm:not-sr-only">Session</span>
          <input
            type="date"
            aria-label="Results date"
            className="rounded border border-border bg-background px-1.5 py-0.5 font-mono text-[11px] text-foreground"
            value={asOf}
            max={latest || undefined}
            onChange={(event) => setPinnedDate(event.target.value || null)}
          />
        </label>
        )}
        {pinnedDate && !pageSession ? (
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
        {onViewChange ? (
          <span className="ml-auto">
            <ResultsViewSwitch view={resultsView} onChange={onViewChange} />
          </span>
        ) : null}
      </div>
      )}
      {noSession ? (
        <p data-testid="v3-universe-funnel-no-session" className="text-[11px] text-muted-foreground">
          No screener session on or before {asOf}.
        </p>
      ) : null}
      {members && members.requested_as_of !== members.as_of && members.as_of ? (
        <p className="font-mono text-[10px] text-muted-foreground">
          No session on {members.requested_as_of}; showing {members.as_of}.
        </p>
      ) : null}


      {sectorTable && sectors.length > 0 && members?.sectors ? (
        <UniverseSectorSummaryTable
          title="Sectors"
          sectors={sectors}
          rankLabel="Largest first"
          selectedSector={sector}
          onSelectSector={setSector}
          membersOf={membersOf}
          compactOnPhone
          caption={`Share of ${formatNumber(members.sectors.count)} rows${
            rsMedian != null ? ` · RS median ${formatRating(rsMedian)}` : ""}`}
        />
      ) : null}

      <section aria-label="Result table" className="min-w-0 space-y-2">
        <div
          id={pageSession ? SESSION_PICKER_ID : undefined}
          className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2 text-[11px] text-muted-foreground"
        >
          {/* With the page's date, the heading shares the count's line, so a row shows sooner (#1142). */}
          {pageSession ? sessionHeading : null}
          <span className={pageSession ? "mr-auto" : undefined}>
            {shownFunnelDate && !noSession ? (
              <>
                <V3UniverseFunnelLine
                  target={{ doc: funnelDoc, docKey: funnelKey, asOf: shownFunnelDate }}
                />
                {runMembers != null ? (
                  <span data-testid="v3-universe-run-members" className="font-semibold text-ink">
                    {` · ${formatNumber(runMembers)} members`}
                  </span>
                ) : null}
              </>
            ) : membersStatus.kind !== "ready" ? null : (
              `${formatNumber(members?.count ?? 0)} matches`
            )}
            {sector ? ` · showing ${formatNumber(sectorRows.length)} in ${sector}` : ""}
            {/* Beside the count it updates, not at the line's end (designer on ade12acd). */}
            <UpdatingBadge
              className="ml-2 align-middle"
              active={membersQuery.isFetching && membersStatus.kind === "ready" && Boolean(members)}
            />
          </span>
          {editColumns?.phoneAdd}
          {sector ? (
            <Button type="button" variant="link" size="sm" className="h-auto p-0 text-[11px]" onClick={() => setSector(null)}>
              Every sector
            </Button>
          ) : null}
        </div>
        {editColumns?.panel}
        {emptyText && membersForDate && membersStatus.kind === "ready" && (members?.count ?? 0) === 0 && members?.as_of ? (
          <p data-testid="v3-universe-no-rows" className="text-[12px] text-ink">
            {emptyText(members.as_of)}
          </p>
        ) : null}
        {resultsView === "grid" ? (
          membersStatus.kind !== "ready" ? (
            <PanelState size="row" testId="v3-universe-rows-state" status={membersStatus} />
          ) : shown.length === 0 ? (
            // No rows: the list's words, never an empty grid (#1197 item 7).
            <p data-testid="v3-universe-no-cards" className="px-1 py-2 text-[12px] text-ink-faint">
              No members for this date.
            </p>
          ) : (
            <ScreenCards
              rows={shown}
              asOf={members?.as_of ?? asOf}
              chartOrigin={chartOrigin}
              fields={cardFields(doc.universe.query, authoring)}
              verdictOf={verdicts ? (row) => verdictOf(row)?.included ?? null : undefined}
              selectedTicker={selectedTicker}
              open={(picked) => {
                const ticker = picked.trim().toUpperCase();
                setSelectedTicker(ticker);
                setReviewTicker(ticker);
              }}
            />
          )
        ) : (
        <div data-testid="v3-universe-rows" className="min-w-0">
          <MembershipAsOfTable
            columns={tableColumns}
            // A failure or first load shows its state alone, never rows it can't vouch for.
            rows={membersStatus.kind !== "ready" ? [] : verdicts ? shown.map((row) => withVerdict(row, verdictOf(row), ruleLabel)) : shown}
            sortField={sortField}
            sortDir={sortDir}
            sortableCols={new Set(members?.fields ?? [])}
            selectedTicker={selectedTicker}
            onSelectTicker={(picked) => {
              // A click opens the quick look over the builder (#474).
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
            formatCell={(column, value) =>
              column === INCLUDED ? (value === true ? "Included" : value === false ? "Excluded" : "—") : formatValue(value)
            }
            // While the rows' state shows below, the table says nothing of its own.
            loading={membersStatus.kind !== "ready"}
            headerMenu={editColumns?.headerMenu}
            headerEnd={editColumns?.headerEnd}
            columnLabels={editColumns ? columnLabels : undefined}
            columnTitles={editColumns ? columnTitles : undefined}
            density="compact"
            scrollMode="page"
            hint="Select a ticker for a quick look. Rows are in the query's order until you sort."
            tickerLink={{ asOf: members?.as_of ?? asOf, from: chartOrigin }}
          />
          {membersStatus.kind !== "ready" ? (
            <PanelState size="row" testId="v3-universe-rows-state" status={membersStatus} />
          ) : null}
        </div>
        )}
        {visible < sectorRows.length ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-8 w-full"
            onClick={() => setVisible((n) => n + PAGE)}
          >
            Show more · {sectorRows.length - shown.length} remaining
          </Button>
        ) : null}
      </section>

      {reviewTicker ? (
        <V3TickerQuickLook
          ticker={reviewTicker}
          asOf={members?.as_of ?? asOf}
          tickers={resultTickers}
          row={sectorRows.find((r) => String(r.ticker ?? "").trim().toUpperCase() === reviewTicker) ?? null}
          fields={members?.fields ?? []}
          verdict={(() => {
            if (!verdicts) return null;
            const found = verdicts.get(reviewTicker);
            return found ? { included: found.included, outcome: outcomeWords(found.matched, ruleLabel) } : null;
          })()}
          chartOrigin={chartOrigin}
          onStep={(next) => {
            setReviewTicker(next);
            setSelectedTicker(next);
          }}
          onClose={() => setReviewTicker(null)}
        />
      ) : null}
      {stockTicker ? (
        <MembershipTickerInspect ticker={stockTicker} asOfDate={members?.as_of ?? asOf} onClose={() => setStockTicker(null)} />
      ) : null}
    </section>
  );
}

/**
 * Under the membership chart (ADR 0097 rules 3 and 5): the preview's own note and its regime
 * note; or why there is no preview, and that the latest run's members show instead.
 */
function AfterRulesNote({
  preview,
  refusal,
  error,
  fromRun,
  updating,
}: {
  preview: AfterRulesPreview | null;
  refusal: AfterRulesRefusal | null;
  error: string | null;
  fromRun: boolean;
  updating: boolean;
}) {
  const fallback = fromRun ? " Members after the rules below are from the latest run of the saved strategy." : "";
  if (preview) {
    return (
      <div data-testid="v3-universe-after-rules-note" className="space-y-0.5 text-[11px] text-ink-muted">
        <p>
          {preview.note}
          {updating ? " Updating…" : ""}
        </p>
        {preview.regime_note ? <p data-testid="v3-universe-regime-note">{preview.regime_note}</p> : null}
      </div>
    );
  }
  if (refusal) {
    // A look-back problem already stands at each field it is about, so it isn't said again here (#1385).
    const others = (refusal.problems ?? []).filter((p) => !isLookBack(p)).map((p) => p.message);
    const problems = [...new Set(others.filter(Boolean))];
    return (
      <div data-testid="v3-universe-after-rules-note" role="note" className="space-y-0.5 text-[11px] text-ink-muted">
        <p data-testid="v3-universe-after-rules-refused">
          {refusal.reason}
          {fallback}
        </p>
        {problems.length ? (
          <ul className="list-disc pl-4">
            {problems.map((message) => (
              <li key={message}>{message}</li>
            ))}
          </ul>
        ) : null}
      </div>
    );
  }
  if (error) {
    return (
      <p data-testid="v3-universe-after-rules-note" className="text-[11px] text-ink-muted">
        Members after the rules couldn't be previewed: {error}
        {fallback}
      </p>
    );
  }
  return (
    <p data-testid="v3-universe-after-rules-note" className="text-[11px] text-ink-muted">
      {updating ? "Previewing members after the rules…" : fromRun ? fallback.trim() : "Members after the rules show here once the preview answers."}
    </p>
  );
}
