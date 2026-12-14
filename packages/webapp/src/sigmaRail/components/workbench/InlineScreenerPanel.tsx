import { useCallback, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Badge } from "@sb/webapp-core/components/ui/badge";
import type { ChartOrigin } from "../../routes";
import { PanelState, panelStatus } from "../PanelState";
import { AS_OF_RANGE_QUERY } from "../../lib/asOfRangeQuery";
import { useAuthoringQuery } from "../../lib/useAuthoring";
import { useDebouncedValue } from "../../lib/useDebouncedValue";
import { formatDate } from "../../lib/format";
import { validateV3Document } from "../../api/strategyV3";
import { fetchScreenSparklines, type UnlistedScreen } from "../../api/screens";
import type { RankedRow, SavedScreen, ScreenTemplateSummary } from "../../types";
import { ConditionPeriodProvider, paramValues, useConditionCharts, type ChartPeriod } from "../strategyV3/V3ConditionCharts";
import { V3QueryEditor, withQuerySentences } from "../strategyV3/V3QueryEditor";
import { nodeWordsOf, useExprView, V3ExprViewProvider } from "../strategyV3/V3ExprView";
import { UNIVERSE_COUNTS_TOPIC, UniverseFunnelProvider, useUniverseQueryCounts } from "../strategyV3/V3UniverseFunnel";
import { V3UniverseResults } from "../strategyV3/V3UniverseResults";
import { diagnosticsUnder, type V3Authoring, type V3Document, type V3Query } from "../strategyV3/v3Document";
import { fieldReading, screenDocument } from "../strategyV3/screenDocument";
import { DateNavigator } from "./DateNavigator";
import { MiniSparklineCard } from "./MiniSparklineCard";
import { ScreenPickerDialog } from "./ScreenPickerDialog";

/** The query's document path in the screen's document: the same place as a strategy's Universe query. */
const QUERY_PATH = "universe.query";
/** Membership over time starts closed on the Screener and keeps the person's choice (#1142 layout). */
export const MEMBERSHIP_STORAGE_KEY = "sigmarail.screener.membership";

/** "No stocks pass every condition on 10 Dec 2026. The counts above…" (#1142 words). */
export const noStocksPass = (session: string) =>
  `No stocks pass every condition on ${formatDate(session)}. The counts above show which condition removes them.`;

export interface InlineScreenerPanelProps {
  /** The screen's version 3 query, or null while none is chosen or loading. */
  query: V3Query | null;
  /** A built-in or saved screen is shown: it runs as it came, even with no condition. */
  loaded: boolean;
  onQueryChange: (query: V3Query) => void;
  /** The page's one date: the rows, the counts and the chart are for it. Null: the latest session. */
  asOf: string | null;
  onAsOfChange: (date: string | null) => void;
  presets: ScreenTemplateSummary[];
  savedScreens: SavedScreen[];
  /** The person's stored screens that aren't version 3 queries (ADR 0113 rule 5). */
  unlisted?: UnlistedScreen[];
  savedScreensLoading?: boolean;
  savedScreensError?: string | null;
  onRetrySavedScreens?: () => void;
  onRetryTemplates?: () => void;
  templatesLoading?: boolean;
  templatesError?: string | null;
  onSelectPreset: (id: string) => void;
  onSelectSaved: (screen: SavedScreen) => void;
  onSave?: (query: V3Query) => void;
  /** Copies the query, unchanged, into a strategy's Universe (ADR 0113 rule 3, #1015). */
  onSendToStrategy?: (query: V3Query) => void;
  /** The saved screen each ticker link names while it is unedited (#473). */
  chartOrigin?: ChartOrigin | null;
  initialViewMode?: "list" | "grid" | null;
  onViewModeChange?: (mode: "list" | "grid") => void;
  screenName?: string | null;
  /** "System template", "Saved screen" or "Shared screen" (#417). */
  screenKind?: string | null;
  /** "template" or "saved screen" when the shown query differs from the loaded one. */
  editedFrom?: string | null;
  /** The screen still on its way: nothing runs and the page says which (#416). */
  loadingScreen?: string | null;
  /** The person's id, so the unlisted notice is shown once per person in this browser. */
  userId?: string | null;
  /** The charts period the person chose, kept in the address (#1143); null: 252 sessions to the date. */
  chartsPeriod?: ChartPeriod | null;
  onChartsPeriodChange?: (period: ChartPeriod) => void;
}

/**
 * The Screener (#1142, ADR 0113 rule 2): a screen's query in the same editor, counts and results as
 * Strategy → Universe, as the Universe query of `screenDocument(query)`. The Screener adds only its
 * header, the date, Load and Save, the grid of cards and Use in strategy.
 */
export function InlineScreenerPanel(props: InlineScreenerPanelProps) {
  const { query } = props;
  const authoringQuery = useAuthoringQuery();
  const doc = useMemo(() => screenDocument(query), [query]);
  // The checker describes each condition in words; a newer edit drops an older answer.
  const checkKey = useDebouncedValue(JSON.stringify(query), 400);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const checkDoc = useMemo(() => doc, [checkKey]);
  const checkQuery = useQuery({
    queryKey: ["screen-v3-validate", checkKey],
    queryFn: () => validateV3Document(checkDoc),
    enabled: Boolean(query),
    staleTime: 60_000,
    retry: false,
  });
  const authoring = authoringQuery.data;
  const descriptions = useMemo(
    () => (authoring ? withQuerySentences(checkQuery.data?.expressions ?? {}, query, QUERY_PATH, authoring) : {}),
    [checkQuery.data, query, authoring],
  );
  const fieldTitles = useMemo(() => {
    const out: Record<string, string> = {};
    for (const field of authoring?.fields ?? []) if (field.title) out[`${field.ns}.${field.name}`] = field.title;
    return out;
  }, [authoring]);
  const nodeWords = useMemo(() => nodeWordsOf(authoring?.nodes ?? []), [authoring]);
  return (
    <UniverseFunnelProvider doc={doc}>
      <V3ExprViewProvider descriptions={descriptions} fieldTitles={fieldTitles} nodeWords={nodeWords}>
        <ConditionPeriodProvider
          defaultEnd={props.asOf}
          source={false}
          chosen={props.chartsPeriod ?? null}
          onChoose={props.onChartsPeriodChange}
        >
        <ScreenerBody
          {...props}
          doc={doc}
          authoring={authoring ?? null}
          authoringStatus={authoringQuery}
          diagnostics={diagnosticsUnder(checkQuery.data?.diagnostics ?? [], QUERY_PATH)}
        />
        </ConditionPeriodProvider>
      </V3ExprViewProvider>
    </UniverseFunnelProvider>
  );
}

function ScreenerBody({
  query,
  loaded,
  onQueryChange,
  asOf,
  onAsOfChange,
  presets,
  savedScreens,
  unlisted = [],
  savedScreensLoading = false,
  savedScreensError = null,
  onRetrySavedScreens,
  onRetryTemplates,
  templatesLoading = false,
  templatesError = null,
  onSelectPreset,
  onSelectSaved,
  onSave,
  onSendToStrategy,
  chartOrigin = null,
  initialViewMode,
  onViewModeChange,
  screenName = null,
  screenKind = null,
  editedFrom = null,
  loadingScreen = null,
  userId = null,
  doc,
  authoring,
  authoringStatus,
  diagnostics,
}: InlineScreenerPanelProps & {
  doc: V3Document;
  authoring: V3Authoring | null;
  authoringStatus: ReturnType<typeof useAuthoringQuery>;
  diagnostics: ReturnType<typeof diagnosticsUnder>;
}) {
  const view = useExprView();
  const counts = useUniverseQueryCounts();
  const [pickerOpen, setPickerOpen] = useState(false);
  const [viewMode, setViewModeState] = useState<"list" | "grid">(initialViewMode ?? "list");
  const setViewMode = (mode: "list" | "grid") => {
    setViewModeState(mode);
    onViewModeChange?.(mode);
  };
  const datesQuery = useQuery({ ...AS_OF_RANGE_QUERY });
  const dates = datesQuery.data ?? [];
  const latest = dates[0] ?? null;
  const shownDate = asOf ?? latest;
  // One stable picker: the results publish it to the counts, and a new function each render
  // would publish again and render again.
  const asOfChange = useRef(onAsOfChange);
  asOfChange.current = onAsOfChange;
  const pickDate = useCallback((date: string | null) => asOfChange.current(date), []);
  // The latest session is not a picked date: the results say "(picked)" only for another one.
  const pickedDate = asOf && asOf !== latest ? asOf : null;
  const session = useMemo(() => ({ value: pickedDate, pick: pickDate }), [pickedDate, pickDate]);
  const loading = Boolean(loadingScreen);
  // A new screen nobody loaded doesn't run over the whole market: it waits for a condition (#416).
  const hasCondition = Boolean(query?.where);
  const canRun = !loading && Boolean(query) && (loaded || hasCondition);
  // Each condition's chart over 252 sessions ending on the page's date (#1143); none for a query
  // that doesn't check.
  const params = useMemo(() => paramValues(doc.params), [doc.params]);
  const charts = useConditionCharts({
    query,
    params,
    defs: doc.defs,
    enabled: canRun && diagnostics.length === 0,
    date: shownDate ?? "",
    onPickDate: pickDate,
    queryPath: QUERY_PATH,
  });

  const priceField = fieldReading(query, "close");
  const ratingField = fieldReading(query, "rs_rating");
  const titleOf = (name: string) => authoring?.fields.find((f) => f.ns === "row" && f.name === name)?.title ?? name;
  const absent = {
    price: priceField ? null : `Add the ${titleOf("close")} column to show it here.`,
    rating: ratingField ? null : `Add the ${titleOf("rs_rating")} column to show it here.`,
  };

  return (
    <div className="min-w-0 w-full flex flex-col bg-card text-card-foreground">
      {/* Name, kind and actions, then the date and the view: at most two lines at 1024px (#1142). */}
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 border-b border-border px-3 py-2">
        {loading ? (
          <span data-testid="screen-loading-name" className="truncate text-sm font-semibold text-ink">
            Loading {loadingScreen}…
          </span>
        ) : (
          <span data-testid="screen-name" className="min-w-0 truncate text-sm font-semibold text-ink" title={screenName ?? undefined}>
            {screenName ?? "New screen"}
          </span>
        )}
        {screenKind && !loading ? (
          <Badge data-testid="screen-kind" variant="outline" className="shrink-0 px-1.5 py-0 text-[10px]">
            {screenKind}
          </Badge>
        ) : null}
        {editedFrom && !loading ? (
          <span data-testid="screen-edited" className="truncate text-[11px] text-ink-muted" title={`Edited from the loaded ${editedFrom}; save it to keep these changes.`}>
            Edited from the {editedFrom}, not saved
          </span>
        ) : null}
        {onSave ? (
          <Button type="button" variant="outline" size="sm" className="h-8 px-2 text-xs" disabled={loading || !query} onClick={() => query && onSave(query)}>
            Save
          </Button>
        ) : null}
        {onSendToStrategy ? (
          <Button type="button" variant="outline" size="sm" className="h-8 px-2 text-xs" disabled={loading || !query} onClick={() => query && onSendToStrategy(query)}>
            Use in strategy
          </Button>
        ) : null}
        <div className="ml-auto flex flex-wrap items-center justify-end gap-2">
          {dates.length > 0 && shownDate ? (
            <DateNavigator currentDate={shownDate} availableDates={dates} compact onChangeDate={pickDate} />
          ) : null}
          <Button type="button" variant="outline" size="sm" className="h-8 px-2.5 text-xs" onClick={() => setPickerOpen(true)}>
            Load screen
          </Button>
          <div className="flex items-center overflow-hidden rounded border border-line bg-surface-sunk">
            <Button type="button" onClick={() => setViewMode("list")} variant={viewMode === "list" ? "secondary" : "ghost"} size="icon"
              className="h-8 w-8 rounded-none" aria-label="List view" aria-pressed={viewMode === "list"} title="List view">
              ☰
            </Button>
            <Button type="button" onClick={() => setViewMode("grid")} variant={viewMode === "grid" ? "secondary" : "ghost"} size="icon"
              className="h-8 w-8 rounded-none" aria-label="Chart grid view" aria-pressed={viewMode === "grid"} title="Chart grid view">
              ⊞
            </Button>
          </div>
        </div>
      </div>

      {datesQuery.isError ? (
        <div className="mx-3 mt-3">
          <PanelState size="inline" testId="screen-dates-error" status={panelStatus(datesQuery, { what: "the dates with data, so the screen has no date to run on" })} />
        </div>
      ) : null}

      {loading ? (
        <PanelState size="inline" className="mx-3 my-4" testId="screen-loading" status={{ kind: "loading", what: loadingScreen ?? "the screen" }} />
      ) : !authoring ? (
        <PanelState size="inline" className="mx-3 my-4" testId="screen-authoring" status={panelStatus(authoringStatus, { what: "the field titles" })} />
      ) : query ? (
        <div className="min-w-0 space-y-2 px-3 py-2">
          <section aria-label="Screen query" data-testid="screen-query" className="space-y-2">
            <V3QueryEditor
              query={query}
              onChange={onQueryChange}
              path={QUERY_PATH}
              doc={doc}
              authoring={authoring}
              diagnostics={diagnostics}
              counts={counts}
              countsTopic={UNIVERSE_COUNTS_TOPIC}
              conditionChart={charts.conditionChart}
              chartPeriod={charts.chartPeriod}
            />
          </section>
          {canRun ? (
            <V3UniverseResults
              doc={doc}
              authoring={authoring}
              onFieldsChange={(fields) => onQueryChange({ ...query, fields })}
              chartOrigin={chartOrigin}
              session={session}
              afterRules={false}
              membershipStorageKey={MEMBERSHIP_STORAGE_KEY}
              emptyText={noStocksPass}
              stockReview
              sectorTable={false}
              grid={
                viewMode === "grid"
                  ? (rows, session, open) => (
                      <ScreenCards rows={rows} asOf={session} chartOrigin={chartOrigin} open={open}
                        priceField={priceField} ratingField={ratingField} absent={absent} />
                    )
                  : null
              }
            />
          ) : (
            <StartScreen
              presets={presets}
              onSelectPreset={onSelectPreset}
              onAdd={() => view?.setOpen(`${QUERY_PATH}.where.items:add`, true)}
              onRank={() => view?.setOpen(`${QUERY_PATH}.order_by`, true)}
              onLoad={() => setPickerOpen(true)}
            />
          )}
        </div>
      ) : null}

      <ScreenPickerDialog
        isOpen={pickerOpen}
        onClose={() => setPickerOpen(false)}
        templates={presets}
        templatesLoading={templatesLoading}
        templatesError={templatesError}
        screens={savedScreens}
        unlisted={unlisted}
        userId={userId}
        screensLoading={savedScreensLoading}
        screensError={savedScreensError}
        onRetryLoad={onRetrySavedScreens}
        onRetryTemplates={onRetryTemplates}
        onSelectTemplate={onSelectPreset}
        onSelectScreen={(s) => {
          onSelectSaved(s);
          setPickerOpen(false);
        }}
      />
    </div>
  );
}

/** The empty page (#1142 words): three examples, three steps, or load a saved screen. */
function StartScreen({
  presets,
  onSelectPreset,
  onAdd,
  onRank,
  onLoad,
}: {
  presets: ScreenTemplateSummary[];
  onSelectPreset: (id: string) => void;
  onAdd: () => void;
  onRank: () => void;
  onLoad: () => void;
}) {
  return (
    <section className="rounded-lg border border-dashed border-line p-4 text-sm" data-testid="screen-start">
      <h3 className="font-semibold text-ink">Start a screen</h3>
      <p className="mt-1 text-xs text-ink-muted">Results appear once the screen has a condition.</p>
      {presets.length > 0 ? (
        <div className="mt-3 flex flex-wrap items-center gap-2 text-xs" data-testid="screen-start-examples">
          <span className="font-medium text-ink">See results now with an example:</span>
          {[...presets.filter((p) => p.status !== "deprecated"), ...presets.filter((p) => p.status === "deprecated")].slice(0, 3).map((preset) => (
            <Button key={preset.id} type="button" variant="outline" size="sm" className="h-8 px-2 text-xs" onClick={() => onSelectPreset(preset.id)}>
              {preset.label}
            </Button>
          ))}
        </div>
      ) : null}
      <p className="mt-3 text-xs text-ink-muted">Or build your own:</p>
      <ol className="mt-3 space-y-2 text-xs text-ink">
        <li className="flex flex-wrap items-center gap-2">
          <span>1.</span>
          <Button type="button" size="sm" className="h-8 px-2 text-xs" onClick={onAdd}>
            Add a condition
          </Button>
          <span className="text-ink-muted">which stocks pass, for example Close above its 50-day average</span>
        </li>
        <li className="flex flex-wrap items-center gap-2">
          <span>2.</span>
          <Button type="button" variant="outline" size="sm" className="h-8 px-2 text-xs" onClick={onRank}>
            Pick how to rank
          </Button>
          <span className="text-ink-muted">the field or formula that orders them</span>
        </li>
        <li className="flex flex-wrap items-center gap-2">
          <span>3.</span>
          <span className="font-medium">Choose how many to keep</span>
          <span className="text-ink-muted">with Keep, above</span>
        </li>
      </ol>
      <p className="mt-3 text-xs text-ink-muted">
        Or{" "}
        <Button type="button" variant="link" className="h-auto p-0 text-xs" onClick={onLoad}>
          load a saved screen
        </Button>
        .
      </p>
    </section>
  );
}

/** The grid view (#1142 item 7): a card per stock, in the query's order, reading the query's own fields. */
function ScreenCards({
  rows,
  asOf,
  chartOrigin,
  open,
  priceField,
  ratingField,
  absent,
  verdictOf,
}: {
  rows: Record<string, unknown>[];
  asOf: string;
  chartOrigin: ChartOrigin | null;
  open: (ticker: string) => void;
  priceField: string | null;
  ratingField: string | null;
  absent: { price: string | null; rating: string | null };
  /** A row's backtest verdict (#1197); without it, cards carry no Included/Excluded mark. */
  verdictOf?: (row: Record<string, unknown>) => boolean | null;
}) {
  const tickers = [...new Set(rows.map((row) => String(row.ticker ?? "").trim().toUpperCase()).filter(Boolean))];
  const sparklines = useQuery({
    queryKey: ["screen-sparklines", asOf, tickers],
    queryFn: () => fetchScreenSparklines(tickers, asOf),
    enabled: Boolean(asOf) && tickers.length > 0,
    staleTime: 600_000,
  });
  return (
    <div data-testid="screen-cards" className="grid gap-2" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 180px), 1fr))" }}>
      {rows.map((row, idx) => {
        const ticker = String(row.ticker ?? "").trim().toUpperCase();
        const card: RankedRow = {
          ...(row as RankedRow),
          ticker,
          close: priceField ? ((row[priceField] as number | null | undefined) ?? null) : null,
          rs_rating: ratingField ? ((row[ratingField] as number | null | undefined) ?? null) : null,
        };
        return (
          <MiniSparklineCard
            key={`${ticker}-${idx}`}
            row={card}
            rank={idx + 1}
            sparkline={sparklines.data?.series[ticker] ?? []}
            sparklineLoading={sparklines.isLoading}
            sparklineError={sparklines.error instanceof Error ? sparklines.error.message : null}
            onClick={() => open(ticker)}
            tickerLink={{ asOf, from: chartOrigin, title: `${ticker} summary for ${asOf}; open in a new tab for the full chart`, onOpen: open }}
            absent={absent}
            verdict={verdictOf ? verdictOf(row) : null}
          />
        );
      })}
    </div>
  );
}
