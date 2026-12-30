import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";

import { fetchPromotionGate } from "../api/live";
import { formatDateRange } from "../lib/format";
import { deployVerdict } from "../lib/deployVerdict";
import { strategyRevision } from "../routes";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useGenerateLocalePath } from "@sb/webapp-core/hooks";
import { backtestRunFromPath, backtestRunPath, strategyPath, type BacktestSection } from "../routes";
import { isPlainClick } from "../lib/plainClick";
import { defaultRunId, failureWords } from "../lib/runFailureWords";
import { byRunTime, isLiveRun, runHeadline, runMeasures, runVersion, runsAlike, runStatusWord, runProgressLine, runStrategyName, runTimeLabel, runTiming } from "../lib/runListWords";
import { runLastSession } from "../lib/campaignFills";
import { IdBadge } from "./IdBadge";
import { latestOrderEvents } from "../lib/orderEvents";
import {
  fetchBacktestReport,
  fetchBacktestSpecDetail,
  fetchBacktestRuns,
  fetchBacktestJobs,
  fetchRunArtifactPreview,
} from "../api/backtests";
import type {
  BacktestPrefill,
  ScreenHandoff,
  BacktestReport,
  BacktestRunSummary,
  BacktestSpecSummary,
  ClosedTradeItem,
  UniverseQueryV1,
  WorkbenchTab,
} from "../types";
import { V3StrategyPanel } from "./strategyV3/V3StrategyPanel";
import { StageBar } from "./StageBar";
import { approvalChecks, nextFromChecks } from "../lib/runApproval";
import { StrategiesLanding } from "./strategyV3/StrategiesLanding";
import { useUnsavedDraftQuestion, type DraftAnswer } from "./strategyV3/useUnsavedDraftQuestion";
import { clearNewDraft, neverSavedDraftInHand, type KeptDraft } from "./strategyV3/v3Draft";
import { canonical } from "./strategyV3/v3Merge";
import type { V3Query } from "./strategyV3/v3Document";
import { EXAMPLE_WALK_STRATEGY } from "../learn/tours";
import { BacktestRunSetupDialog } from "./BacktestRunSetupDialog";
import { RunFunnelPanel } from "./runSlots/RunFunnelPanel";
import { RunAlphaTab } from "./runSlots/RunAlphaTab";
import { RunExecutionTab } from "./runSlots/RunExecutionTab";
import { RunPortfolioTab } from "./runSlots/RunPortfolioTab";
import { RunRiskTab } from "./runSlots/RunRiskTab";
import { RunUniverseTab } from "./runSlots/RunUniverseTab";
import { RunRuleNames } from "./runSlots/ruleNames";
import { MonthlyReturnsHeatmap } from "./MonthlyReturnsHeatmap";
import { TradeAnalyticsPanel } from "./TradeAnalyticsPanel";
import { ClosedTradesTable } from "./ClosedTradesTable";
import { TradeCandlestickModal } from "./TradeCandlestickModal";
import { RegimeSectorAttribution } from "./RegimeSectorAttribution";
import { MultiRunCompareView } from "./MultiRunCompareView";
import { ActiveBacktestBanner } from "./ActiveBacktestBanner";
import { REPORT_PREPARE_RETRY_MS, ReportPartBoundary, reportNotReady, retryReport, RunReportFailed, RunReportWaiting } from "./RunReportStatus";
import { LiveLogDrawer } from "./LiveLogDrawer";
import { PromotePanel } from "./PromotePanel";
import { OptimizerView } from "./OptimizerView";
import { UniversalCandidateExplorer } from "./workbench/UniversalCandidateExplorer";
import { OrderDetailsDialog, orderFacts, orderWords, scrubberCandidates, tradeForOrder, type OrderFact } from "./reportRecorded";
import { BenchmarkComparisonPanel } from "./workbench/BenchmarkComparisonPanel";
import { DayZeroShiftedTimelinePanel } from "./workbench/DayZeroShiftedTimelinePanel";
import { RecommendationsPanel } from "./RecommendationsPanel";
import { isVersion3Run } from "../lib/recommendations";
import { highlightWords, provenanceName, provenanceValue, RESULT_SECTIONS, SECTION_NAMES, SLOT_SECTIONS, splitWarnings } from "../lib/reportWords";
import { UnderwaterDrawdownPanel } from "./workbench/UnderwaterDrawdownPanel";
import { AssetAllocationTreemap } from "./workbench/AssetAllocationTreemap";
import { PortfolioExposurePanel } from "./workbench/PortfolioExposurePanel";
import { RollingStatsMatrix } from "./workbench/RollingStatsMatrix";
import { RunIdDetails } from "./RunIdDetails";
import { RunVerdict } from "./RunVerdict";
import { MeasureRow } from "./MeasureRow";
import { MetricsGrid } from "./MetricsGrid";
import { RunFilterBar, type RunFilters, INITIAL_RUN_FILTERS } from "./RunFilterBar";
import { PanelState, panelStatus, type WholePanelStatus } from "./PanelState";
import { RunScreenerTable } from "./RunScreenerTable";
import { About } from "./About";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Badge } from "@sb/webapp-core/components/ui/badge";
import {
  Alert,
  AlertDescription,
  AlertTitle,
} from "@sb/webapp-core/components/ui/alert";
import { Checkbox } from "@sb/webapp-core/components/forms/checkbox";
import { Tabs, TabsList, TabsTrigger } from "@sb/webapp-core/components/ui/tabs";
import { Slider } from "@sb/webapp-core/components/ui/slider";
import {
  Table as WorkspaceTable,
  TableBody as WorkspaceTableBody,
  TableCell as WorkspaceTableCell,
  TableHead as WorkspaceTableHead,
  TableHeader as WorkspaceTableHeader,
  TableRow as WorkspaceTableRow,
} from "@sb/webapp-core/components/ui/table";
import {
  forgetRunDetails,
  prefetchRunDetails,
  runArtifactsQuery,
  runClosedTradesQuery,
  runDaySnapshotsQuery,
  runMonthlyReturnsQuery,
  runOrdersQuery,
  runTradeAnalyticsQuery,
} from "../lib/runDetailQueries";
import { DecisionTimelineFor } from "./DecisionTimeline";
import { SECTION_NAMES as TAB_NAMES } from "../tabs/tabModel";


function localePath(generateLocalePath: (path: string) => string, path: string) {
  return generateLocalePath(path.replace(/^\/+/, ""));
}

function formatPeriod(run: BacktestRunSummary): string {
  const start = run.period_start ?? "";
  const end = run.period_end ?? "";
  if (!start && !end) return "—";
  return formatDateRange(start, end);
}

function RunListItem({
  run,
  href,
  selected,
  checked,
  onSelect,
  onToggleCheck,
  onViewLog,
  showId = false,
}: {
  run: BacktestRunSummary;
  /** Another row matches this one on every word, so this one shows its Backtest badge (#1004). */
  showId?: boolean;
  /** The run's own address, so a row opens in a new tab and can be shared (#610). */
  href: string;
  selected: boolean;
  checked?: boolean;
  onSelect: () => void;
  onToggleCheck?: () => void;
  onViewLog?: (jobId: string, irId?: string | null, status?: string) => void;
}) {
  const isDone = run.status === "done";
  const isFailed = run.status === "failed";
  const hasLog = isFailed || run.status === "cancelled";
  const status = runStatusWord(run.status);
  const revision = runVersion(run);
  const headline = runHeadline(run);
  const measures = runMeasures(run);
  const strategy = runStrategyName(run);
  const timing = runTiming(run.schedule);

  return (
    <div
      onClick={onSelect}
      data-testid="run-list-item"
      data-run-id={run.run_id}
      className={`group relative flex w-full cursor-pointer items-start gap-2.5 border-b border-line px-3 py-2.5 text-left transition-colors ${
        selected
          ? "border-l-2 border-l-accent bg-accent-soft/60"
          : "border-l-2 border-l-transparent hover:bg-surface-sunk"
      }`}
    >
      <div className="pt-0.5" onClick={(e) => e.stopPropagation()}>
        <Checkbox
          checked={checked}
          disabled={!isDone}
          onCheckedChange={() => onToggleCheck?.()}
          title="Select for comparison"
          aria-label="Select for comparison"
        />
      </div>
      <a
        href={href}
        data-testid="run-list-link"
        aria-current={selected ? "page" : undefined}
        onClick={(event) => {
          // A plain click opens the run in this tab through the row's handler; any other click
          // (command, control, shift, middle) is the browser's: a new tab or window.
          if (isPlainClick(event)) event.preventDefault();
          else event.stopPropagation();
        }}
        className="block min-w-0 flex-1 rounded-sm text-inherit no-underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent"
      >
        <div className="flex items-start justify-between gap-1.5">
          <span className="min-w-0 truncate text-[12px] font-semibold text-ink" title={strategy}>
            {strategy}
          </span>
          <span
            className={`shrink-0 rounded border px-1.5 py-px text-[9.5px] font-semibold ${RUN_STATUS_STYLE[run.status ?? ""] ?? "border-line text-ink-muted"}`}
          >
            {status}
          </span>
        </div>

        <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[9.5px] text-ink-muted font-mono">
          {revision ? (
            <span className="font-sans text-ink-muted" title={`Version id: ${run.ir_content_hash}`}>
              {revision}
            </span>
          ) : null}
          {run.revision_stale ? (
            <span
              className="rounded bg-amber-500/15 px-1 py-0.2 text-[8.5px] text-amber-400 border border-amber-500/30"
              title={`Ran an earlier version of the strategy than the one saved now (version ids ${String(run.ir_content_hash ?? "")} and ${String(run.spec_ir_content_hash ?? "")}).`}
            >
              ⚠ older version
            </span>
          ) : null}
          <span>{formatPeriod(run)}</span>
          {timing ? (
            <span data-testid="run-timing" className="font-sans">
              · {timing}
            </span>
          ) : null}
        </div>

        {measures ? (
          <MeasureRow testIdPrefix="run" measures={measures} className="mt-1 text-[10.5px]" />
        ) : headline ? (
          <div
            className={`mt-1 truncate text-[10.5px] ${isFailed ? "text-rose-400" : "text-ink"}`}
            title={headline}
          >
            {headline}
          </div>
        ) : null}

        {runTimeLabel(run.run_timestamp) ? (
          <div data-testid="run-time" className="mt-1 truncate text-[9px] text-ink-faint">
            {runTimeLabel(run.run_timestamp)}
          </div>
        ) : null}
      </a>
      {/* Ids stay out of the row's words; a row only its id tells apart shows its badge (#1004). */}
      {showId ? (
        <div className="self-end" onClick={(e) => e.stopPropagation()}>
          <IdBadge kind="backtest" id={run.run_id} />
        </div>
      ) : null}
      {hasLog && onViewLog ? (
        <div className="self-end">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={(e) => {
              e.stopPropagation();
              onViewLog(run.run_id, run.ir_id, run.status);
            }}
            className="h-6 px-1.5 text-[10px]"
            title="View log"
            aria-label="View log"
          >
            Log
          </Button>
        </div>
      ) : null}
    </div>
  );
}

/** `?new=choose`: "How do you want to begin?", asked for by "New strategy" (#431). */
const CHOOSE = "choose";

const RUN_STATUS_STYLE: Record<string, string> = {
  done: "border-emerald-500/40 text-emerald-500",
  running: "border-sky-500/40 text-sky-500",
  pending: "border-amber-500/40 text-amber-500",
  failed: "border-rose-500/40 text-rose-500",
  cancelled: "border-line text-ink-muted",
};

/**
 * The run page's way to paper, labelled for what the gate says of this run (#923): "Deploy to
 * paper" only when it can go; otherwise it says it can't yet, with the gate's reason, and doesn't
 * invite a deployment. The same words as Deploy's verdict (deployVerdict).
 */
function RunStageBar({
  runId,
  irId,
  run,
  schedule,
  onOpen,
}: {
  runId: string;
  irId: string;
  run?: BacktestRunSummary;
  schedule?: BacktestRunSummary["schedule"];
  onOpen?: () => void;
}) {
  const gateQuery = useQuery({
    queryKey: ["promotion-gate", runId, irId.trim()],
    queryFn: () => fetchPromotionGate(irId.trim(), runId),
    retry: false,
    staleTime: 60_000,
    enabled: Boolean(onOpen),
  });
  if (!onOpen) return <StageBar irId={irId} current="backtests" />;
  const verdict = deployVerdict({
    run: { ...(run ?? { run_id: runId }), schedule: schedule ?? run?.schedule } as BacktestRunSummary,
    gate: gateQuery.data,
    gateError: gateQuery.error,
    gateLoading: gateQuery.isLoading,
  });
  // The run's way to paper is the Paper stage: its state in the chip, its reason as Next, and its
  // one action beside it; nothing is said twice (#929 review 2).
  const action =
    verdict.kind === "can_deploy" ? (
      <Button type="button" size="sm" className="h-7" onClick={onOpen}>
        Deploy to paper
      </Button>
    ) : verdict.kind === "check_failed" ? (
      <Button type="button" variant="outline" size="sm" className="h-7" onClick={onOpen}>
        Open in Deploy
      </Button>
    ) : null;
  // Every missing step, as Deploy says it (#949 point 1), in the gate's own words (ADR 0103 rule 3).
  const next = verdict.kind === "gate_failed" ? nextFromChecks(approvalChecks(gateQuery.data)) ?? undefined : undefined;
  return <StageBar irId={irId} current="backtests" paper={{ verdict, action, next }} />;
}

function ReportPanel({
  report,
  run,
  schedule,
  runSubTab,
  onRunSubTabChange,
  onPromote,
  onEditInComposer,
}: {
  report: BacktestReport;
  /** The run's row in the runs list: its strategy's name and result sentence head the page (#870). */
  run?: BacktestRunSummary;
  /** The run's schedule from the runs list, when the report itself does not carry one (#842). */
  schedule?: BacktestRunSummary["schedule"];
  runSubTab: BacktestSection;
  onRunSubTabChange: (section: BacktestSection) => void;
  onPromote?: () => void;
  onEditInComposer?: () => void;
}) {

  const [expandedArtifact, setExpandedArtifact] = useState<string | null>(null);
  const isV3 = Boolean(report.v3_sessions);
  const [snapshotIndex, setSnapshotIndex] = useState(0);
  const [selectedTradeModal, setSelectedTradeModal] = useState<ClosedTradeItem | null>(null);
  const [selectedOrder, setSelectedOrder] = useState<{ symbol: string; facts: OrderFact[] } | null>(null);

  const handleSelectTrade = useCallback((trade: ClosedTradeItem | null) => {
    setSelectedTradeModal(trade);
    const url = new URL(window.location.href);
    if (trade) {
      url.searchParams.set("trade", trade.id);
      url.searchParams.set("campaign", trade.symbol);
    } else {
      url.searchParams.delete("trade");
      url.searchParams.delete("campaign");
      url.searchParams.delete("symbol");
    }
    window.history.replaceState({}, "", url.toString());
  }, []);

  // A run outside the list's rows has no row to carry its version's save time (#1040 review):
  // the runs list serves it for one run of the same strategy and version, so ask for that one.
  const versionHash = report.provenance?.ir_content_hash ?? null;
  const savedAtQuery = useQuery({
    queryKey: ["backtest-version-saved-at", report.ir_id, versionHash],
    queryFn: () => fetchBacktestRuns({ limit: 1, irId: report.ir_id!, irContentHash: versionHash! }),
    enabled: !run && Boolean(report.ir_id && versionHash),
    staleTime: Infinity,
  });
  const versionSavedAt: string | null | "loading" = run
    ? (run.ir_content_saved_at ?? null)
    : savedAtQuery.isLoading && savedAtQuery.fetchStatus !== "idle"
      ? "loading"
      : (savedAtQuery.data?.[0]?.ir_content_saved_at ?? null);

  const monthlyReturnsQuery = useQuery({
    ...runMonthlyReturnsQuery(report.run_id),
    enabled: Boolean(report.run_id),
  });

  const tradeAnalyticsQuery = useQuery({
    ...runTradeAnalyticsQuery(report.run_id),
    enabled: Boolean(report.run_id),
  });

  // The strategy's title for the highlights (#552); the same query the slot tabs' rule names use.
  const strategyQuery = useQuery({
    queryKey: ["backtest-spec-detail", report.ir_id],
    queryFn: () => fetchBacktestSpecDetail(String(report.ir_id)),
    enabled: Boolean(report.ir_id),
    staleTime: 60_000,
  });
  const strategyTitle = strategyQuery.data?.title ?? null;
  // The served highlights in words, leaving out those the Metrics grid already shows (#1003).
  const highlights = (report.highlights ?? []).flatMap((h) => {
    const words = highlightWords(h);
    return words == null ? [] : [words];
  });
  const timing = runTiming(report.schedule ?? schedule);
  // Warnings for the reader stay in Warnings; developer lines go to Technical details (#548).
  const { reader: readerWarnings, developer: developerNotes } = splitWarnings(report);

  const artifactsQuery = useQuery({
    ...runArtifactsQuery(report.run_id),
    enabled: Boolean(report.run_id),
  });

  const artifactPreviewQuery = useQuery({
    queryKey: ["backtest-artifact-preview", report.run_id, expandedArtifact],
    queryFn: () => fetchRunArtifactPreview(report.run_id, expandedArtifact!),
    enabled: Boolean(report.run_id && expandedArtifact),
  });

  const ordersQuery = useQuery({
    ...runOrdersQuery(report.run_id),
    enabled: Boolean(report.run_id),
  });

  const closedTradesQuery = useQuery({
    ...runClosedTradesQuery(report.run_id),
    enabled: Boolean(report.run_id),
  });

  // Deep-linking: sync URL ?trade=<id> and ?campaign=<symbol> to modal on load / data arrival
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const tradeParam = params.get("trade");
    const campaignParam = params.get("campaign") || params.get("symbol");
    if (!tradeParam && !campaignParam) return;
    if (selectedTradeModal) return;

    const allTrades = [
      ...(closedTradesQuery.data?.trades ?? []),
      ...(closedTradesQuery.data?.open_trades ?? []),
    ];
    if (allTrades.length === 0) return;

    if (tradeParam) {
      const match = allTrades.find((t) => t.id === tradeParam);
      if (match) {
        setSelectedTradeModal(match);
        return;
      }
    }
    if (campaignParam) {
      const match = allTrades.find(
        (t) => t.symbol.toUpperCase() === campaignParam.toUpperCase(),
      );
      if (match) {
        setSelectedTradeModal(match);
      }
    }
  }, [closedTradesQuery.data, selectedTradeModal]);

  const snapshotsQuery = useQuery({
    ...runDaySnapshotsQuery(report.run_id),
    // A version 3 run's trade window reads its decisions from the run's record (#1212).
    enabled: Boolean(report.run_id) && !isV3,
  });

  const snapshots = snapshotsQuery.data?.snapshots ?? [];
  const activeSnapshot =
    snapshots.length > 0
      ? snapshots[Math.min(snapshotIndex, snapshots.length - 1)]
      : null;

  const zeroOrders =
    report.metrics?.total_orders === 0 ||
    (ordersQuery.data?.total === 0 && ordersQuery.isSuccess);

  // One row per order with its latest status, not one per order event (#578).
  const orderRows = useMemo(() => latestOrderEvents(ordersQuery.data?.orders ?? []), [ordersQuery.data?.orders]);
  /** What clicking an order opens: its trade when one matches, else the order's own details. */
  const orderLabels = useMemo(() => {
    const allTrades = [...(closedTradesQuery.data?.trades ?? []), ...(closedTradesQuery.data?.open_trades ?? [])];
    return new Map(
      orderRows.map((row) => {
        const sym = String(row.symbolValue ?? row.Symbol ?? row.symbol ?? "—");
        const label = !sym || sym === "—" ? "No details" : tradeForOrder(row, sym, allTrades) ? "Open trade" : "Open order details";
        return [row, label] as const;
      }),
    );
  }, [orderRows, closedTradesQuery.data]);
  const orderOpensLabel = (row: Record<string, unknown>, _sym: string) => orderLabels.get(row) ?? "Open order details";

  const selectOrder = (
    row: Record<string, unknown>,
    _idx: number,
    timeStr: string,
    dir: string,
    sym: string,
  ) => {
    if (!sym || sym === "—") return;
    const allTrades = [
      ...(closedTradesQuery.data?.trades ?? []),
      ...(closedTradesQuery.data?.open_trades ?? []),
    ];
    const match = tradeForOrder(row, sym, allTrades);
    if (match) {
      handleSelectTrade(match);
      return;
    }
    setSelectedOrder({ symbol: sym, facts: orderFacts(row, timeStr, dir) });
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col p-4">
      {/* Header Info */}
      <div className="mb-4">
        <h2 data-testid="report-strategy-name" className="text-base font-semibold text-ink">
          {run?.spec_title || strategyTitle || "Strategy not recorded"}
        </h2>
        {run && runMeasures(run) ? (
          <MeasureRow testIdPrefix="report" measures={runMeasures(run)!} className="mb-2 text-[12px]" />
        ) : run && runHeadline(run) ? (
          <p data-testid="report-headline" className="mb-2 text-[12px] text-ink">
            {runHeadline(run)}
          </p>
        ) : null}
        <div className="flex flex-wrap items-start justify-between gap-2">
          <RunIdDetails runId={report.run_id} strategyId={report.ir_id} />
          <div className="flex items-center gap-2">
            {onEditInComposer && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={onEditInComposer}
              >
                <span>Open in the editor</span>
              </Button>
            )}
          </div>
        </div>
        {report.ir_id ? (
          <div className="mt-2">
            <RunStageBar runId={report.run_id} irId={report.ir_id} run={run} schedule={report.schedule ?? schedule} onOpen={onPromote} />
          </div>
        ) : null}
        {report.period || timing ? (
          <div className="mt-1 flex flex-wrap items-baseline gap-x-3 text-[12px] text-ink-muted">
            {report.period ? (
              <span data-testid="report-period">
                Period:{" "}
                <span className="font-medium text-ink">{formatDateRange(report.period.start || null, report.period.end || null)}</span>
              </span>
            ) : null}
            {timing ? (
              <span data-testid="report-timing">
                Timing: <span className="font-medium text-ink">{timing}</span>
              </span>
            ) : null}
            {report.period && report.run_timestamp ? (
              <span className="font-mono text-[11px] text-ink-faint">
                · {runTimeLabel(report.run_timestamp) ?? report.run_timestamp}
              </span>
            ) : null}
          </div>
        ) : null}
        {/* The run's decide value's timeline, from the Spec (ADR 0101, #946); a run without a
            schedule traded at the open. */}
        <div className="mt-2">
          <DecisionTimelineFor decide={(report.schedule ?? schedule)?.decide ?? "before_open"} />
        </div>
      </div>

      {/* One row of section tabs at every width, grouped: the results, then the five slots in
          pipeline order (#552). On a narrow screen the row scrolls sideways (#536) and a line
          above it names the section shown. */}
      <div className="mb-4 min-w-0 pb-1">
        <p data-testid="report-section-current" className="mb-1 text-[11px] text-ink-muted md:hidden">
          Showing: <span className="font-semibold text-ink">{SECTION_NAMES[runSubTab]}</span>
        </p>
        <Tabs value={runSubTab} onValueChange={(value) => onRunSubTabChange(value as BacktestSection)}>
          <TabsList
            aria-label="Report sections"
            className="h-10 w-full justify-start overflow-x-auto overflow-y-hidden whitespace-nowrap rounded-none border-b bg-transparent p-0 [scrollbar-width:thin]"
          >
            <span aria-hidden="true" className="px-2 text-[9.5px] font-semibold uppercase tracking-wider text-ink-faint">
              Results
            </span>
            {/* #559: a version 3 run has no day scrubber; its slot tabs hold the recorded decisions. */}
            {RESULT_SECTIONS.filter((section) => !(isV3 && section === "scrubber")).map((section) => (
              <TabsTrigger key={section} value={section} className="h-9 rounded-none px-3 text-xs">
                {SECTION_NAMES[section]}
                {section === "trades" && closedTradesQuery.data?.total ? ` (${closedTradesQuery.data.total})` : ""}
                {section === "scrubber" && snapshots.length > 0 ? ` (${snapshots.length} days)` : ""}
              </TabsTrigger>
            ))}
            {isV3 ? (
              <>
                <span aria-hidden="true" className="ml-2 border-l border-line px-2 text-[9.5px] font-semibold uppercase tracking-wider text-ink-faint">
                  Strategy slots
                </span>
                {SLOT_SECTIONS.map((section) => (
                  <TabsTrigger key={section} value={section} className="h-9 rounded-none px-3 text-xs">
                    {SECTION_NAMES[section]}
                  </TabsTrigger>
                ))}
              </>
            ) : null}
          </TabsList>
        </Tabs>
      </div>

      {zeroOrders ? (
        <Card className="mb-4 space-y-1 border-amber-500/30 bg-amber-50/50 px-3 py-2.5 shadow-none dark:bg-amber-950/20">
          <Badge variant="warning" className="w-fit">No orders recorded</Badge>
          <p className="mt-1 text-[11px] text-warn/90">
            Check that the market data service is available and the universe returned rows for the backtest window.
          </p>
        </Card>
      ) : null}

      {/* OVERVIEW SUBTAB */}
      {runSubTab === "overview" ? (
        <>
          {/* The result and the run's settings come first (#550); the detail panels follow in the
              order a person asks: against the benchmark, drawdown, where the result came from. */}
          <RunVerdict
            report={report}
            versionSavedAt={versionSavedAt}
            trades={
              closedTradesQuery.isLoading
                ? "loading"
                : // #1486: null when the run didn't record the count, or it couldn't be read: unknown, not 0.
                  (closedTradesQuery.data?.total ?? null)
            }
          />

          {/* 1. Benchmark Comparison & Active Risk Card */}
          <section className="mb-4">
            <ReportPartBoundary key={report.run_id}>
              <BenchmarkComparisonPanel runId={report.run_id} />
            </ReportPartBoundary>
          </section>

          {/* 2. Underwater Drawdown & Recovery Analysis */}
          <section className="mb-4">
            <UnderwaterDrawdownPanel runId={report.run_id} />
          </section>

          {/* 3. The run as a funnel: Universe, Alpha picks, Portfolio (issue #439). */}
          {isV3 ? (
            <section className="mb-4">
              <RunFunnelPanel runId={report.run_id} />
            </section>
          ) : null}

          {/* Recommendations speak in schema 2 settings (alpha model type, trailing stops,
              breakeven ratchet, tranche targets), which a version 3 strategy doesn't have, so
              they are hidden for version 3 runs until they can name the run's own rules (#444). */}
          {isVersion3Run(report) ? null : <RecommendationsPanel report={report} />}

          {/* Shifted Timeline Matrix (Day 0 Baseline) */}
          <section className="mb-4">
            <DayZeroShiftedTimelinePanel
              runId={report.run_id}
              isV3={isVersion3Run(report)}
              totalOrders={report.metrics?.total_orders}
            />
          </section>

          {/* Asset Volume Treemap & Capital Concentration */}
          <section className="mb-4">
            <AssetAllocationTreemap runId={report.run_id} />
          </section>

          {/* Portfolio exposure */}
          <section className="mb-4">
            <PortfolioExposurePanel runId={report.run_id} />
          </section>

          {/* Rolling Performance Statistics Matrix */}
          <section className="mb-4">
            <RollingStatsMatrix runId={report.run_id} />
          </section>

          {/* Monthly Returns Heatmap */}
          <MonthlyReturnsHeatmap
            data={monthlyReturnsQuery.data}
            status={panelStatus(monthlyReturnsQuery, { what: "the monthly returns" })}
          />

          <MetricsGrid report={report} />
        </>
      ) : null}

      {/* TRADES & EXCURSIONS SUBTAB */}
      {runSubTab === "trades" ? (
        <>
          {/* Trade Quality Scorecards & MAE/MFE Scatter */}
          <TradeAnalyticsPanel
            data={tradeAnalyticsQuery.data}
            status={panelStatus(tradeAnalyticsQuery, { what: "the trade analytics" })}
          />

          {/* Closed & Open Trades DataGrid */}
          <ClosedTradesTable
            trades={closedTradesQuery.data?.trades ?? []}
            openTrades={closedTradesQuery.data?.open_trades ?? []}
            total={closedTradesQuery.data?.total}
            totalReason={closedTradesQuery.data?.total_reason}
            openTotal={closedTradesQuery.data?.open_count}
            status={panelStatus(closedTradesQuery, { what: "the trade log" })}
            onSelectTrade={(t) => handleSelectTrade(t)}
            chartOrigin={
              report.ir_id
                ? { kind: "strategy", id: report.ir_id, revision: strategyRevision(report.provenance?.ir_content_hash) }
                : null
            }
          />

          {/* Execution Orders */}
          {ordersQuery.data && ordersQuery.data.count > 0 ? (
            <section className="mb-4">
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">
                Orders ({orderRows.length})
              </h3>
              {ordersQuery.data.truncated ? (
                <p className="mt-0.5 text-[11px] text-ink-muted">
                  From the first {ordersQuery.data.count} of {ordersQuery.data.total ?? "?"} order events; later orders are not shown.
                </p>
              ) : null}
              <div className="mt-2 md:hidden max-h-56 space-y-2 overflow-auto rounded border border-line bg-surface p-2">
                {orderRows.map((row, idx) => {
                  const { isoDay: timeStr, day, dir, side, shares, fillPrice, status, sym } = orderWords(row);
                  return (
                    <Card
                      key={String(row.orderId ?? row.id ?? idx)}
                      role="button"
                      tabIndex={0}
                      aria-label={`${orderOpensLabel(row, sym)}: ${sym} ${dir} ${timeStr}`}
                      onClick={() => selectOrder(row, idx, timeStr, dir, sym)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          selectOrder(row, idx, timeStr, dir, sym);
                        }
                      }}
                      className="cursor-pointer space-y-2 p-3 shadow-none hover:bg-surface-sunk/60"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="font-mono text-sm font-semibold text-ink">{sym}</div>
                          <div className="text-xs text-muted-foreground">{day}</div>
                        </div>
                        <Badge variant={dir === "buy" ? "success" : dir === "sell" ? "destructive" : "muted"} className="shrink-0">
                          {side}
                        </Badge>
                      </div>
                      <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
                        <span className="text-muted-foreground">Shares</span><span className="text-right tabular-nums">{shares}</span>
                        <span className="text-muted-foreground">Fill price</span><span className="text-right tabular-nums">{fillPrice}</span>
                        <span className="text-muted-foreground">Status</span><span className="text-right">{status}</span>
                      </div>
                      <span className="block text-xs font-medium text-accent-ink">{orderOpensLabel(row, sym)} →</span>
                    </Card>
                  );
                })}
              </div>
              <div className="mt-2 hidden max-h-56 overflow-auto rounded border border-line bg-surface md:block">
                <WorkspaceTable className="w-full text-left text-[11px]">
                  <WorkspaceTableHeader className="sticky top-0 bg-surface-sunk text-ink-faint">
                    <WorkspaceTableRow>
                      <WorkspaceTableHead className="px-2 py-1">Date</WorkspaceTableHead>
                      <WorkspaceTableHead className="px-2 py-1">Symbol</WorkspaceTableHead>
                      <WorkspaceTableHead className="px-2 py-1">Side</WorkspaceTableHead>
                      <WorkspaceTableHead className="px-2 py-1">Shares</WorkspaceTableHead>
                      <WorkspaceTableHead className="px-2 py-1">Fill price</WorkspaceTableHead>
                      <WorkspaceTableHead className="px-2 py-1">Status</WorkspaceTableHead>
                    </WorkspaceTableRow>
                  </WorkspaceTableHeader>
                  <WorkspaceTableBody>
                    {orderRows.map((row, idx) => {
                      const { isoDay: timeStr, day, dir, side, shares, fillPrice, status, sym } = orderWords(row);
                      return (
                        <WorkspaceTableRow
                          key={String(row.orderId ?? row.id ?? idx)}
                          onClick={() => selectOrder(row, idx, timeStr, dir, sym)}
                          className="border-t border-line hover:bg-surface-sunk/60 cursor-pointer transition-colors"
                          title={`${orderOpensLabel(row, sym)}: ${sym}`}
                        >
                          <WorkspaceTableCell className="whitespace-nowrap px-2 py-1 text-[10px] text-ink-muted">{day}</WorkspaceTableCell>
                          <WorkspaceTableCell className="px-2 py-1 font-mono font-medium text-ink">
                            {sym}
                          </WorkspaceTableCell>
                          <WorkspaceTableCell className="px-2 py-1">
                            <span className={`inline-block font-semibold ${dir === "buy" ? "text-emerald-500" : dir === "sell" ? "text-rose-500" : "text-ink"}`}>
                              {side}
                            </span>
                          </WorkspaceTableCell>
                          <WorkspaceTableCell className="px-2 py-1 tabular-nums text-ink">{shares}</WorkspaceTableCell>
                          <WorkspaceTableCell className="px-2 py-1 tabular-nums text-ink">{fillPrice}</WorkspaceTableCell>
                          <WorkspaceTableCell className="px-2 py-1 text-ink-muted">{status}</WorkspaceTableCell>
                        </WorkspaceTableRow>
                      );
                    })}
                  </WorkspaceTableBody>
                </WorkspaceTable>
              </div>
            </section>
          ) : null}
        </>
      ) : null}

      {/* SLOT TABS (#330): what a version 3 run's rules and allocation did, from runFacts. */}
      <RunRuleNames irId={report.ir_id} runHash={report.provenance?.ir_content_hash}>
      {runSubTab === "universe" ? (
        isV3 ? <RunUniverseTab runId={report.run_id} /> : <p className="text-[12px] text-ink-muted">Universe results are recorded for version 3 runs only.</p>
      ) : null}
      {runSubTab === "alpha" ? (
        isV3 ? <RunAlphaTab runId={report.run_id} /> : <p className="text-[12px] text-ink-muted">Alpha results are recorded for version 3 runs only.</p>
      ) : null}
      {runSubTab === "portfolio" ? (
        isV3 ? <RunPortfolioTab runId={report.run_id} /> : <p className="text-[12px] text-ink-muted">Portfolio results are recorded for version 3 runs only.</p>
      ) : null}
      {runSubTab === "risk" ? (
        isV3 ? <RunRiskTab runId={report.run_id} /> : <p className="text-[12px] text-ink-muted">Risk results are recorded for version 3 runs only.</p>
      ) : null}
      {runSubTab === "execution" ? (
        isV3 ? <RunExecutionTab runId={report.run_id} /> : <p className="text-[12px] text-ink-muted">Execution results are recorded for version 3 runs only.</p>
      ) : null}
      </RunRuleNames>

      {/* ATTRIBUTION & MACRO SUBTAB */}
      {runSubTab === "attribution" ? (
        <RegimeSectorAttribution runId={report.run_id} />
      ) : null}

      {/* DAY SCRUBBER SUBTAB */}
      {runSubTab === "scrubber" ? (
        isV3 ? (
          <p data-testid="scrubber-v3" className="text-[12px] text-ink-muted">
            A version 3 run records each day&apos;s decisions, reasons and target weights per ticker: see the Universe,
            Alpha and Portfolio tabs.
          </p>
        ) : snapshots.length > 0 ? (
          <section className="mb-4 space-y-3">
            <Card className="space-y-3.5 p-3.5 shadow-none">
              <div className="flex items-center justify-between">
                <h3 className="text-[12px] font-bold text-ink">
                  Point-in-Time Day Scrubber
                </h3>
                <span className="font-mono text-[11px] text-accent font-semibold">
                  Snapshot {snapshotIndex + 1} of {snapshots.length}
                </span>
              </div>
              <Slider
                min={0}
                max={Math.max(0, snapshots.length - 1)}
                step={1}
                value={[Math.min(snapshotIndex, snapshots.length - 1)]}
                onValueChange={([index]) => setSnapshotIndex(index ?? 0)}
                aria-label="Select historical snapshot"
                className="mt-3"
              />
              {activeSnapshot ? (
                <div className="mt-3 grid grid-cols-2 sm:grid-cols-4 gap-2 rounded border border-line bg-surface-sunk p-2.5 text-[11px]">
                  <div>
                    <span className="text-[9.5px] text-ink-faint block uppercase font-bold">Session Date</span>
                    <span className="font-mono font-bold text-ink">{String(activeSnapshot.date ?? "—")}</span>
                  </div>
                  <div>
                    <span className="text-[9.5px] text-ink-faint block uppercase font-bold">Universe As-Of</span>
                    <span className="font-mono font-bold text-ink">{String(activeSnapshot.as_of ?? "—")}</span>
                  </div>
                  <div>
                    <span className="text-[9.5px] text-ink-faint block uppercase font-bold">Portfolio Equity</span>
                    <span className="font-mono font-bold text-emerald-400">
                      {activeSnapshot.equity != null ? `$${Number(activeSnapshot.equity).toLocaleString()}` : "—"}
                    </span>
                  </div>
                  <div>
                    <span className="text-[9.5px] text-ink-faint block uppercase font-bold">Active Holdings</span>
                    <span className="font-mono font-bold text-ink">
                      {Array.isArray(activeSnapshot.holdings) ? `${activeSnapshot.holdings.length} positions` : "—"}
                    </span>
                  </div>
                </div>
              ) : null}
            </Card>

            {activeSnapshot && (
              <UniversalCandidateExplorer
                candidates={scrubberCandidates(activeSnapshot)}
                mode="historical"
                asOfDate={String(activeSnapshot.date ?? activeSnapshot.as_of ?? "")}
                title="Point-in-Time Universe & Attribution"
                subtitle={`Candidates evaluated by strategy on ${activeSnapshot.date}`}
              />
            )}
          </section>
        ) : (
          <div className="rounded border border-line bg-surface p-4 text-center text-[12px] text-ink-muted">
            No daily snapshots recorded for this run.
          </div>
        )
      ) : null}

      {highlights.length > 0 ? (
        <section className="mb-4">
          <h3 className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">
            Highlights
          </h3>
          <ul className="mt-2 space-y-1">
            {highlights.map((words) => (
              <li key={words} className="rounded border border-line bg-surface px-2.5 py-1.5 text-[12px] text-ink">
                {words}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {readerWarnings.length > 0 ? (
        <section className="mb-4">
          <h3 className="text-[11px] font-semibold uppercase tracking-wider text-warn">
            Warnings
          </h3>
          <ul className="mt-2 space-y-1">
            {readerWarnings.map((w) => (
              <li
                key={w}
                className="rounded border border-warn/30 bg-warn-soft px-2.5 py-1.5 text-[12px] text-warn"
              >
                {w}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {/* Developer material sits behind one collapsed fold at the end (#552). */}
      {report.provenance || developerNotes.length > 0 || (artifactsQuery.data && artifactsQuery.data.count > 0) ? (
        <details data-testid="report-technical-details" className="mb-4 rounded border border-line bg-surface px-3 py-2">
          <summary className="cursor-pointer select-none text-[12px] font-semibold text-ink-muted hover:text-ink">
            Technical details
          </summary>
          {developerNotes.length > 0 ? (
            <ul data-testid="report-developer-notes" className="mt-2 space-y-1 text-[12px] text-ink-muted">
              {developerNotes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          ) : null}
          {report.provenance ? (
            <section className="mt-2">
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">Where this run came from</h3>
              <dl className="mt-2 grid grid-cols-1 gap-1.5 text-[12px] sm:grid-cols-2">
                {Object.entries(report.provenance)
                  .filter(([, v]) => v != null && v !== "")
                  .map(([key, value]) => (
                    <div key={key} className="flex gap-2">
                      <dt className="shrink-0 text-[10px] text-ink-faint">{provenanceName(key)}</dt>
                      <dd className="whitespace-pre-wrap break-all font-mono text-ink-muted">{provenanceValue(value)}</dd>
                    </div>
                  ))}
              </dl>
            </section>
          ) : null}
          {artifactsQuery.data && artifactsQuery.data.count > 0 ? (
            <section className="mt-3">
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">
                Artifacts
              </h3>
              <ul className="mt-2 space-y-1">
                {artifactsQuery.data.artifacts.map((a) => {
                  const atype = String(a.artifact_type ?? "");
                  const open = expandedArtifact === atype;
                  return (
                    <li key={atype} className="rounded border border-line bg-surface">
                      <Button
                        type="button"
                        className="flex h-auto w-full items-baseline justify-between gap-2 rounded-none px-2.5 py-1.5 text-left font-mono text-[11px]"
                        variant="ghost"
                        onClick={() =>
                          setExpandedArtifact((prev) => (prev === atype ? null : atype))
                        }
                      >
                        <span className="text-ink">{atype}</span>
                        <span className="text-ink-faint">
                          {a.json_bytes != null
                            ? `${a.json_bytes.toLocaleString()} B`
                            : "—"}{" "}
                          · {open ? "Collapse" : "Expand"}
                        </span>
                      </Button>
                      {open ? (
                        <div className="border-t border-line px-2.5 py-2">
                          {artifactPreviewQuery.isPending || artifactPreviewQuery.isError ? (
                            <PanelState
                              size="row"
                              testId="artifact-preview-state"
                              status={panelStatus(artifactPreviewQuery, { what: "this file's preview" })}
                            />
                          ) : artifactPreviewQuery.data?.error ? (
                            <p className="text-[11px] text-warn">
                              {artifactPreviewQuery.data.error}
                            </p>
                          ) : (
                            <pre className="max-h-64 overflow-auto font-mono text-[10px] text-ink-muted whitespace-pre-wrap">
                              {artifactPreviewQuery.data?.preview ?? "—"}
                            </pre>
                          )}
                        </div>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            </section>
          ) : null}
        </details>
      ) : null}

      {selectedOrder ? (
        <OrderDetailsDialog symbol={selectedOrder.symbol} facts={selectedOrder.facts} onClose={() => setSelectedOrder(null)} />
      ) : null}

      {selectedTradeModal ? (
        <RunRuleNames irId={report.ir_id} runHash={report.provenance?.ir_content_hash}>
          <TradeCandlestickModal
            trade={selectedTradeModal}
            runId={report.run_id}
            runLastSession={runLastSession(report)}
            decisionEvents={snapshotsQuery.data?.decision_events ?? []}
            strategyHash={report.provenance?.ir_content_hash}
            v3={isV3}
            onClose={() => handleSelectTrade(null)}
          />
        </RunRuleNames>
      ) : null}
    </div>
  );
}

function RunsTab({
  onPromoteRun,
  onEditInComposer,
  compareRunIds = [],
}: {
  onPromoteRun?: (runId: string) => void;
  onEditInComposer?: (run: BacktestRunSummary) => void;
  compareRunIds?: string[];
}) {
  const location = useLocation();
  const navigate = useNavigate();
  const generateLocalePath = useGenerateLocalePath();
  const { runId: selectedRunId, section } = backtestRunFromPath(location.pathname);

  const setSelectedRunId = useCallback(
    (id: string | null) => {
      navigate(localePath(generateLocalePath, id ? backtestRunPath(id) : "/backtests"));
    },
    [navigate, generateLocalePath],
  );

  const initialCompareRunIds = useMemo(() => {
    const p = new URLSearchParams(window.location.search);
    const cr = p.get("compare_runs") || p.get("compare");
    if (!cr) return [];
    return cr
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  }, []);

  const initialIrId = useMemo(() => {
    const p = new URLSearchParams(window.location.search);
    return p.get("ir_id") || p.get("spec") || undefined;
  }, []);

  const [checkedRunIds, setCheckedRunIds] = useState<string[]>(
    compareRunIds.length >= 2 ? compareRunIds : initialCompareRunIds,
  );
  const [isCompareMode, setIsCompareMode] = useState<boolean>(
    compareRunIds.length >= 2 || initialCompareRunIds.length >= 2 || new URLSearchParams(window.location.search).get("view") === "compare",
  );
  const [viewMode, setViewMode] = useState<"split" | "table">("split");
  // Below the wide layout the page shows one thing at a time (#870): an open run's report, or the
  // run list with its filters, one tap apart. Wide screens show both side by side as before.
  const [narrowList, setNarrowList] = useState(false);
  // A run the bare /backtests list opened by itself keeps the list in front on a phone; a run the
  // person chose (a link, a row, "Open the run") opens its report first.
  const autoOpenedRunId = useRef<string | null>(null);
  useEffect(() => setNarrowList(Boolean(selectedRunId) && selectedRunId === autoOpenedRunId.current), [selectedRunId]);
  const [filters, setFilters] = useState<RunFilters>(() => ({
    ...INITIAL_RUN_FILTERS,
    irId: initialIrId,
  }));
  const [logModalJob, setLogModalJob] = useState<{
    jobId: string;
    irId?: string | null;
    status?: string;
  } | null>(null);
  const [newBacktestOpen, setNewBacktestOpen] = useState(false);

  // Synchronize comparison run IDs, ir_id filter, and view mode to the address bar
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (checkedRunIds.length > 0) {
      params.set("compare_runs", checkedRunIds.join(","));
    } else {
      params.delete("compare_runs");
      params.delete("compare");
    }
    if (filters.irId && filters.irId !== "all") {
      params.set("ir_id", filters.irId);
    } else {
      params.delete("ir_id");
      params.delete("spec");
    }
    if (isCompareMode) {
      params.set("view", "compare");
    } else {
      params.delete("view");
    }
    const newUrl = `${window.location.pathname}?${params.toString()}`;
    window.history.replaceState(null, "", newUrl);
  }, [checkedRunIds, filters.irId, isCompareMode]);

  const jobsQuery = useQuery({
    queryKey: ["backtest-jobs", "recent", filters.irId],
    queryFn: () => fetchBacktestJobs(15),
    refetchInterval: (query) => {
      const jobs = query.state.data ?? [];
      const live = jobs.some(
        (j) => j.status === "pending" || j.status === "running",
      );
      return live ? 2500 : 20_000;
    },
  });

  // Search once typing pauses, not per keystroke (#576): each term was its own request, and the
  // list blanked to "0 / 0" while each loaded.
  const typedSearch = filters.search.trim();
  const [search, setSearch] = useState(typedSearch);
  useEffect(() => {
    // Clearing the box (Reset) shows every run at once; typed terms wait for a pause.
    const timer = setTimeout(() => setSearch(typedSearch), typedSearch ? 300 : 0);
    return () => clearTimeout(timer);
  }, [typedSearch]);

  const runsQuery = useQuery({
    queryKey: [
      "backtest-runs",
      filters.status,
      filters.irId,
      filters.minSharpe,
      filters.returnTier,
      filters.maxDd,
      search,
    ],
    queryFn: () =>
      fetchBacktestRuns({
        limit: 100,
        status: filters.status,
        irId: filters.irId && filters.irId !== "all" ? filters.irId : undefined,
        minSharpe:
          filters.minSharpe !== "all"
            ? parseFloat(filters.minSharpe)
            : undefined,
        minReturn:
          filters.returnTier === "positive"
            ? 0.0001
            : filters.returnTier === "high"
              ? 0.1
              : undefined,
        maxDd:
          filters.maxDd !== "all" ? parseFloat(filters.maxDd) : undefined,
        search: search || undefined,
        includeJobs: true,
      }),
    // Queued and running runs are shown once, at the top of this list (#553), so the list itself
    // refreshes while any is live. Each refresh reads the whole run list, so it is slower than the
    // jobs banner's 2.5 s.
    refetchInterval: (query) => ((query.state.data ?? []).some(isLiveRun) ? 5000 : 20_000),
    // The last list stays on screen while another search or filter loads, marked as updating.
    placeholderData: keepPreviousData,
  });
  const runsUpdating = typedSearch !== search || runsQuery.isPlaceholderData;

  // Newest first by when each run was made, whatever form its time came in (#596).
  const runs = useMemo(() => byRunTime(runsQuery.data ?? []), [runsQuery.data]);
  // Each strategy's name by its id, from the runs list, so a run in progress reads by name (#861).
  const strategyNames = useMemo(() => {
    const out: Record<string, string> = {};
    for (const run of runs) if (run.ir_id && run.spec_title) out[run.ir_id] = run.spec_title;
    return out;
  }, [runs]);
  const jobs = jobsQuery.data ?? [];

  // Client-side additional facet filtering
  const filteredRuns = useMemo(() => {
    return runs.filter((r) => {
      if (filters.irId && filters.irId !== "all" && r.ir_id !== filters.irId) {
        return false;
      }
      if (filters.alphaType !== "all" && r.alpha_type !== filters.alphaType) {
        return false;
      }
      if (
        filters.universeType !== "all" &&
        r.universe_type !== filters.universeType
      ) {
        return false;
      }
      if (
        filters.returnTier === "negative" &&
        (r.total_return == null || r.total_return >= 0)
      ) {
        return false;
      }
      if (filters.minOrders && (!r.total_orders || r.total_orders <= 0)) {
        return false;
      }
      return true;
    });
  }, [runs, filters]);
  const alikeRunIds = useMemo(() => runsAlike(filteredRuns), [filteredRuns]);

  // The bare /backtests list opens on the newest finished run (#567): never a failed or running
  // one. With no finished run, nothing is selected.
  useEffect(() => {
    if (selectedRunId || isCompareMode) return;
    const opening = defaultRunId(filteredRuns);
    autoOpenedRunId.current = opening ?? null;
    if (opening) navigate(localePath(generateLocalePath, backtestRunPath(opening)), { replace: true });
  }, [selectedRunId, isCompareMode, filteredRuns, navigate, generateLocalePath]);

  // Canonicalize /backtests/:runId (no section) -> /overview.
  useEffect(() => {
    if (!selectedRunId) return;
    if (location.pathname.endsWith(`/${selectedRunId}`)) {
      navigate(localePath(generateLocalePath, backtestRunPath(selectedRunId, "overview")), { replace: true });
    }
  }, [selectedRunId, location.pathname, navigate, generateLocalePath]);

  const handleToggleCheck = (runId: string) => {
    setCheckedRunIds((prev) => {
      const next = prev.includes(runId)
        ? prev.filter((id) => id !== runId)
        : prev.length < 6
          ? [...prev, runId]
          : prev;
      return next;
    });
  };

  // A search or filter can hide the open run (#596): the list no longer offers it, so the page
  // asks for one it does offer instead of loading a run the person can't see in the list.
  const narrowed = filters.search.trim() !== "" ||
    (Object.keys(INITIAL_RUN_FILTERS) as (keyof RunFilters)[]).some(
      (key) => key !== "search" && filters[key] !== INITIAL_RUN_FILTERS[key] && !(key === "irId" && filters.irId === "all"),
    );
  // The runs list's state (#1000): loading, failed, or empty with its next step.
  const runsListStatus: WholePanelStatus = runsQuery.isError && !runsQuery.data
    ? { kind: "failed", what: "your backtest runs", error: runsQuery.error, retrying: runsQuery.isFetching, onRetry: () => void runsQuery.refetch() }
    : runsQuery.isPending
      ? { kind: "loading", what: "your backtest runs", onRetry: () => void runsQuery.refetch() }
      : runs.length === 0 && !narrowed
        ? {
            kind: "empty",
            text: "No backtests yet. Run one from a strategy.",
            next: { label: "Open Strategies", onClick: () => navigate(localePath(generateLocalePath, "/strategies")) },
          }
        : filteredRuns.length === 0
          ? { kind: "empty", text: "No runs match these filters.", next: { label: "Reset the filters", onClick: () => setFilters(INITIAL_RUN_FILTERS) } }
          : { kind: "ready" };
  const openRunHidden = Boolean(
    selectedRunId && narrowed && runsQuery.isSuccess && !runsUpdating && !filteredRuns.some((r) => r.run_id === selectedRunId),
  );
  const nextVisibleRun = defaultRunId(filteredRuns) ?? filteredRuns[0]?.run_id ?? null;

  // A run still queued, running or failed has no report yet: asking would cache a 404 that then
  // shows as an error the moment the run finishes (#860). A finished run's report can still be
  // on its way, so a 404 is asked again for about two minutes, shown as being prepared.
  const selectedRun = runs.find((r) => r.run_id === selectedRunId);
  const selectedRunStatus = selectedRun?.status;
  const runHasNoReport = selectedRunStatus === "failed" || selectedRunStatus === "running" || selectedRunStatus === "pending";
  const reportEnabled = Boolean(selectedRunId && !isCompareMode && viewMode === "split" && !openRunHidden);
  const reportQuery = useQuery({
    queryKey: ["backtest-report", selectedRunId],
    queryFn: () => fetchBacktestReport(selectedRunId!),
    // Until the list says the run's status, a report request could race an unfinished run.
    enabled: reportEnabled && !runsQuery.isPending && !runHasNoReport,
    retry: retryReport,
    retryDelay: REPORT_PREPARE_RETRY_MS,
  });
  const reportPreparing = reportNotReady(reportQuery.failureReason) || reportNotReady(reportQuery.error);

  // The run id comes from the address, so the detail panels' requests start with the report's
  // instead of queueing until it answers (#604). A run the list shows as failed or running gets
  // a placeholder rather than the panels, so nothing is fetched for it, and nothing unfinished
  // is cached as its result.
  const queryClient = useQueryClient();
  // Only once the list says the run finished: a queued run's answers are empty, and caching them
  // showed "No orders recorded" beside a finished run's 114 orders until a reload (#922).
  const runUnfinished = !selectedRunStatus || runHasNoReport;
  useEffect(() => {
    if (!reportEnabled || !selectedRunId || runUnfinished) return;
    prefetchRunDetails(queryClient, selectedRunId, section === "overview", selectedRun?.ir_schema_version === 3);
  }, [queryClient, reportEnabled, selectedRunId, section, runUnfinished, selectedRun?.ir_schema_version]);
  // When the open run finishes, anything read for it while it ran is dropped and read again.
  const seenLive = useRef<{ runId: string | null; live: boolean }>({ runId: null, live: false });
  useEffect(() => {
    const live = selectedRunStatus === "pending" || selectedRunStatus === "running";
    const before = seenLive.current;
    if (selectedRunId && before.runId === selectedRunId && before.live && !live && selectedRunStatus) {
      forgetRunDetails(queryClient, selectedRunId);
      void queryClient.invalidateQueries({ queryKey: ["backtest-report", selectedRunId] });
    }
    seenLive.current = { runId: selectedRunId ?? null, live };
  }, [queryClient, selectedRunId, selectedRunStatus]);

  const narrowShowsRun = viewMode === "split" && Boolean(selectedRunId || isCompareMode) && !narrowList;

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      <header className={`space-y-2 border-b bg-background px-3 py-1.5 ${narrowShowsRun ? "hidden lg:block" : ""}`}>
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <About what="Backtests">Review results, compare runs, and continue a strategy into deployment.</About>

          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" size="sm" onClick={() => setNewBacktestOpen(true)}>
              New backtest
            </Button>
            <div className="flex items-center gap-1" role="group" aria-label="Run layout">
              <Button
                type="button"
                onClick={() => setViewMode("split")}
                variant={viewMode === "split" ? "secondary" : "outline"}
                size="sm"
                title="Split view: sidebar list + active run inspector"
              >
                Run details
              </Button>
              <Button
                type="button"
                onClick={() => setViewMode("table")}
                variant={viewMode === "table" ? "secondary" : "outline"}
                size="sm"
                title="Full-width strategy run screener table"
              >
                Table
              </Button>
            </div>

            {checkedRunIds.length >= 2 ? (
              <Button
                type="button"
                onClick={() => {
                  setViewMode("split");
                  setIsCompareMode(true);
                  setNarrowList(false);
                }}
                size="sm"
              >
                Compare ({checkedRunIds.length})
              </Button>
            ) : null}

            {checkedRunIds.length > 0 ? (
              <Button
                type="button"
                onClick={() => {
                  setCheckedRunIds([]);
                  setIsCompareMode(false);
                }}
                variant="ghost"
                size="sm"
              >
                Clear ({checkedRunIds.length})
              </Button>
            ) : null}
          </div>
        </div>

        <RunFilterBar filters={filters} onChange={setFilters} runs={runs} filteredCount={filteredRuns.length} updating={runsUpdating} loading={runsQuery.isPending} />
      </header>

      {/* Main Body: Full Table Mode vs Split Inspector Mode */}
      {viewMode === "table" ? (
        <div className="min-h-0 flex-1 overflow-auto p-3 sm:p-4">
          <RunScreenerTable
            runs={filteredRuns}
            selectedRunId={selectedRunId}
            onSelectRun={(rid) => {
              setSelectedRunId(rid);
              setViewMode("split");
              setIsCompareMode(false);
            }}
            checkedRunIds={checkedRunIds}
            onToggleCheck={handleToggleCheck}
            onPromoteRun={onPromoteRun}
            onEditInComposer={onEditInComposer}
            onViewLog={(jobId, irId, status) =>
              setLogModalJob({ jobId, irId, status })
            }
          />
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col bg-background lg:flex-row">
          {/* Left Filtered Runs Sidebar */}
          <aside
            data-testid="runs-list-pane"
            className={`${narrowShowsRun ? "hidden lg:flex" : "flex"} min-h-0 w-full flex-1 flex-col border-b bg-background lg:w-80 lg:flex-none lg:border-b-0 lg:border-r`}
          >
            <div className="min-h-0 flex-1 overflow-y-auto divide-y divide-line/60">
              {runsListStatus.kind !== "ready" ? (
                <div className="flex min-h-40 p-2">
                  <PanelState testId="runs-list-state" status={runsListStatus} />
                </div>
              ) : (
                filteredRuns.map((run) => (
                  <RunListItem
                    key={run.run_id}
                    run={run}
                    showId={alikeRunIds.has(run.run_id)}
                    href={localePath(generateLocalePath, backtestRunPath(run.run_id))}
                    selected={run.run_id === selectedRunId && !isCompareMode}
                    checked={checkedRunIds.includes(run.run_id)}
                    onSelect={() => {
                      setSelectedRunId(run.run_id);
                      setIsCompareMode(false);
                      setNarrowList(false);
                    }}
                    onToggleCheck={() => handleToggleCheck(run.run_id)}
                    onViewLog={(jobId, irId, status) =>
                      setLogModalJob({ jobId, irId, status })
                    }
                  />
                ))
              )}
            </div>
          </aside>

          {/* Right Active Run Inspector / Compare Pane */}
          <main
            data-testid="run-pane"
            className={`${narrowShowsRun ? "flex" : "hidden lg:flex"} min-h-0 min-w-0 flex-1 flex-col overflow-y-auto bg-surface-raised`}
          >
            <div className="flex items-center border-b border-line px-3 py-2 lg:hidden">
              <Button type="button" variant="outline" size="sm" onClick={() => setNarrowList(true)}>
                ← All runs
              </Button>
            </div>
            <ActiveBacktestBanner
              jobs={jobs}
              strategyNames={strategyNames}
              onViewLog={(jobId, irId, status) =>
                setLogModalJob({ jobId, irId, status })
              }
            />

            {isCompareMode && checkedRunIds.length >= 2 ? (
              <MultiRunCompareView
                runIds={checkedRunIds}
                summaries={runs}
                onClose={() => setIsCompareMode(false)}
                onSelectRun={(rid) => {
                  setSelectedRunId(rid);
                  setIsCompareMode(false);
                }}
              />
            ) : runsListStatus.kind === "loading" || runsListStatus.kind === "failed" || (!selectedRunId && runsListStatus.kind === "empty") ? (
              // The list beside it says what is happening; this pane adds no second sign (#1000). On a
              // phone the list is hidden while a run is open, so this pane carries the list's state there.
              <div className="flex flex-1">
                {narrowShowsRun ? (
                  <div className="flex flex-1 lg:hidden">
                    <PanelState testId="run-pane-state" status={runsListStatus} />
                  </div>
                ) : null}
              </div>
            ) : !selectedRunId ? (
              <div className="flex flex-1 items-center justify-center p-8 text-[13px] text-ink-muted">
                Select a run from the list.
              </div>
            ) : openRunHidden ? (
              <div data-testid="run-hidden" className="flex flex-1 flex-col items-center justify-center gap-3 p-8 text-center text-[13px] text-ink-muted">
                <p>The open run isn&apos;t in the list: your search or filters hide it.</p>
                <div className="flex flex-wrap justify-center gap-2">
                  {nextVisibleRun ? (
                    <Button
                      type="button"
                      size="sm"
                      onClick={() => navigate(localePath(generateLocalePath, backtestRunPath(nextVisibleRun, "overview")))}
                    >
                      Open {runStrategyName(filteredRuns.find((r) => r.run_id === nextVisibleRun)!)}
                    </Button>
                  ) : null}
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => setFilters(INITIAL_RUN_FILTERS)}
                  >
                    Clear search and filters
                  </Button>
                </div>
                {nextVisibleRun ? <p className="text-[11px]">Or pick a run from the list.</p> : null}
              </div>
            ) : runs.find((r) => r.run_id === selectedRunId)?.status === "failed" ? (
              <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
                <Card className="max-w-lg space-y-3 p-6 text-left shadow-none">
                  <div className="flex items-center justify-center gap-2">
                    <Badge variant="destructive">Failed</Badge>
                    <h3 className="text-base font-semibold text-foreground">Backtest run</h3>
                  </div>
                  {(() => {
                    const failed = runs.find((r) => r.run_id === selectedRunId);
                    const words = failureWords(failed?.error_message);
                    return (
                      <div data-testid="run-failure" className="space-y-2">
                        <p className="text-sm text-foreground">{words.sentence}</p>
                        <p className="text-xs text-ink-muted">{words.next}</p>
                        {failed?.spec_title ? <p className="text-xs text-ink-muted">Strategy: {failed.spec_title}</p> : null}
                        <details className="text-xs text-ink-muted">
                          <summary className="cursor-pointer select-none hover:text-ink">Details</summary>
                          <div className="mt-2 space-y-1 rounded border border-line bg-surface p-3 font-mono text-[11px]">
                            <div>Run ID: {selectedRunId}</div>
                            {words.details ? (
                              <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all text-rose-300">{words.details}</pre>
                            ) : (
                              <div>No error message was recorded.</div>
                            )}
                          </div>
                        </details>
                      </div>
                    );
                  })()}
                  <div className="mt-4 flex justify-center gap-2">
                    <Button
                      type="button"
                      onClick={() => {
                        const r = runs.find((item) => item.run_id === selectedRunId);
                        setLogModalJob({
                          jobId: selectedRunId,
                          irId: r?.ir_id,
                          status: r?.status,
                        });
                      }}
                      variant="outline"
                      size="sm"
                    >
                      View execution log
                    </Button>
                  </div>
                </Card>
              </div>
            ) : selectedRunStatus === "running" || selectedRunStatus === "pending" ? (
              <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
                <Card data-testid="run-in-progress" className="max-w-lg space-y-3 p-6 text-left shadow-none">
                  <div className="flex items-center justify-center gap-2">
                    <Badge variant="info">{runStatusWord(selectedRunStatus)}</Badge>
                    <h3 className="text-base font-semibold text-foreground">Backtest run</h3>
                  </div>
                  {selectedRun && runProgressLine(selectedRun) ? (
                    <p data-testid="run-in-progress-phase" className="mt-2 text-center text-[13px] font-medium text-ink">
                      {runProgressLine(selectedRun)}
                    </p>
                  ) : null}
                  <p className="mt-2 text-xs text-ink-muted">
                    {selectedRunStatus === "pending"
                      ? "This run is waiting to start. Its report opens here when it finishes."
                      : "The engine is simulating this run. Its report opens here when it finishes."}
                  </p>
                  <div className="mt-4 flex justify-center gap-2">
                    <Button
                      type="button"
                      onClick={() => {
                        const r = runs.find((item) => item.run_id === selectedRunId);
                        setLogModalJob({
                          jobId: selectedRunId,
                          irId: r?.ir_id,
                          status: r?.status,
                        });
                      }}
                      variant="outline"
                      size="sm"
                    >
                      View run logs
                    </Button>
                  </div>
                </Card>
              </div>
            ) : reportQuery.isPending || (reportQuery.isError && reportQuery.isFetching) ? (
              <RunReportWaiting key={selectedRunId} preparing={reportPreparing} onRetry={() => void reportQuery.refetch()} />
            ) : reportQuery.isError ? (
              <RunReportFailed error={reportQuery.error} onRetry={() => void reportQuery.refetch()} />
            ) : reportQuery.data ? (
              <ReportPartBoundary whole key={selectedRunId} onRetry={() => {
                void queryClient.invalidateQueries({ queryKey: ["backtest-report", selectedRunId] });
                void queryClient.invalidateQueries({ queryKey: ["benchmark-comparison", selectedRunId] });
              }}>
              <ReportPanel
                report={reportQuery.data}
                run={selectedRun}
                schedule={runs.find((item) => item.run_id === selectedRunId)?.schedule}
                runSubTab={section}
                onRunSubTabChange={(s) => {
                  if (selectedRunId) navigate(localePath(generateLocalePath, backtestRunPath(selectedRunId, s)));
                }}
                onPromote={
                  onPromoteRun && selectedRunId
                    ? () => onPromoteRun(selectedRunId)
                    : undefined
                }
                onEditInComposer={
                  onEditInComposer
                    ? () => {
                        const r = runs.find((item) => item.run_id === selectedRunId);
                        if (r) onEditInComposer(r);
                      }
                    : undefined
                }
              />
              </ReportPartBoundary>
            ) : null}
          </main>
        </div>
      )}

      {logModalJob ? (
        <LiveLogDrawer
          jobId={logModalJob.jobId}
          irId={logModalJob.irId}
          strategyName={logModalJob.irId ? strategyNames[logModalJob.irId] : null}
          status={logModalJob.status}
          onClose={() => setLogModalJob(null)}
        />
      ) : null}
      <BacktestRunSetupDialog
        open={newBacktestOpen}
        onOpenChange={setNewBacktestOpen}
        initialIrId={filters.irId === "all" ? undefined : filters.irId}
        onQueued={(irId, queued) => {
          setFilters((current) => ({ ...current, irId }));
          // Open the queued run, so the detail pane shows it rather than an older run (#436).
          const runId = queued.run_id ?? queued.job_id;
          if (runId) {
            setSelectedRunId(runId);
            setIsCompareMode(false);
          }
        }}
      />
    </div>
  );
}

export function BacktestView({
  activeTab,
  onTabChange,
  savedScreenId,
  liveSpec,
  backtestPrefill,
  routeStrategyIrId = null,
  screenHandoff = null,
  onScreenHandoffDone,
  onStartFromScreen,
}: {
  activeTab: WorkbenchTab;
  onTabChange: (tab: WorkbenchTab) => void;
  savedScreenId: number | string | null;
  liveSpec: UniverseQueryV1 | null;
  backtestPrefill?: BacktestPrefill | null;
  /** From `/strategies/:irId` — null when untitled draft. */
  routeStrategyIrId?: string | null;
  /** A screen sent from Screens, for the strategy editor's Universe query (issue #429). */
  screenHandoff?: ScreenHandoff | null;
  onScreenHandoffDone?: () => void;
  /** A saved screen chosen on "How do you want to begin?" starts a draft the way Screens does (#431). */
  /** `answered` is what the person said about a draft in the way, asked on "How do you want to begin?". */
  onStartFromScreen?: (query: V3Query, name: string, answered?: DraftAnswer) => void;
}) {
  const navigate = useNavigate();
  const location = useLocation();
  const generateLocalePath = useGenerateLocalePath();
  const [paperRunId, setPaperRunId] = useState<string | null>(null);
  const [optimizerCompareRunIds, setOptimizerCompareRunIds] = useState<string[]>([]);
  const [loadedComposeSpec, setLoadedComposeSpec] = useState<BacktestSpecSummary | null>(null);

  const handlePromoteRun = useCallback((runId: string) => {
    setPaperRunId(runId);
    onTabChange("deploy");
  }, [onTabChange]);

  const handleJumpToRun = useCallback((runId: string) => {
    navigate(localePath(generateLocalePath, backtestRunPath(runId)));
  }, [navigate, generateLocalePath]);

  const handleCompareRuns = useCallback((runIds: string[]) => {
    setOptimizerCompareRunIds(runIds);
    onTabChange("runs");
  }, [onTabChange]);

  /** A saved strategy by id; with none, a new blank draft (`?new=blank`), never the landing. */
  const navigateToStrategy = useCallback(
    (irId: string | null, options?: { replace?: boolean }) => {
      const path = irId ? strategyPath(irId) : `${strategyPath(null)}?new=blank`;
      navigate(localePath(generateLocalePath, path), { replace: options?.replace });
    },
    [navigate, generateLocalePath],
  );
  // Strategies with no strategy and no new draft asked for reopens the last one, or offers a start (#715 C1).
  // A strategy a run was opened with is the last one too, so it doesn't stand before a waiting draft (#1402).
  // Read from the address as it is now: Strategies' own "?new=blank" for a screen from Screens
  // can still be in flight when the panel is done with the screen, and for that one render the
  // landing would reopen the last strategy over the new draft (#1142, #998 item 1).
  const liveSearch = window.location.pathname === location.pathname ? window.location.search : location.search;
  const search = new URLSearchParams(liveSearch);
  const newDraft = search.get("new");
  // "New strategy" asks for "How do you want to begin?" by address (#431); nothing is created there.
  const choosing = newDraft === CHOOSE;
  const showLanding =
    activeTab === "compose" && !routeStrategyIrId && !screenHandoff && (choosing || !newDraft);
  // A screen sent from Screens is a new draft, and the address says so. Otherwise, once the screen
  // is taken or refused, the landing would reopen the last strategy over the draft or the refusal
  // (#998 item 1).
  /** The screen whose new draft's address has been shown; a return from there to choosing is the browser's Back. */
  const screenAtDraft = useRef<number | null>(null);
  const dropScreen = useRef(onScreenHandoffDone);
  dropScreen.current = onScreenHandoffDone;
  useEffect(() => {
    if (!screenHandoff) screenAtDraft.current = null;
    if (!screenHandoff || activeTab !== "compose" || routeStrategyIrId) return;
    if (newDraft === "blank") screenAtDraft.current = screenHandoff.id;
    if (newDraft && !choosing) return;
    // Back from the screen's draft, while it waited for something: the screen goes with it.
    if (screenAtDraft.current === screenHandoff.id) dropScreen.current?.();
    else navigateToStrategy(null, { replace: true });
  }, [screenHandoff, activeTab, routeStrategyIrId, newDraft, choosing, navigateToStrategy]);

  /** The draft agreed to be discarded, held for the worked example's load; leaving it drops the answer (#1359). */
  const discardForExample = useRef<string | null>(null);
  /** The draft "Keep my draft" opens in the editor at `?new=blank`; leaving that address drops it. */
  const draftToOpen = useRef<KeptDraft | null>(null);
  useEffect(() => {
    if (newDraft !== "example") discardForExample.current = null;
    if (newDraft !== "blank") draftToOpen.current = null;
  }, [newDraft]);
  const { beforeReplacing, draftQuestion } = useUnsavedDraftQuestion();
  /**
   * The editor's never-saved draft the browser couldn't store, held whenever the editor isn't on
   * the page (How do you want to begin?, Runs, Optimize, Paper) until it is opened in the editor
   * again or the person agrees to discard it. Leaving for Screens or Monitor still loses it (#1399).
   */
  const [heldDraft, setHeldDraft] = useState<KeptDraft | null>(null);
  // Read as the page is drawn: another tab, or an answer just given, may have changed what is stored.
  /** The never-saved draft in hand, chosen in one place: the held one unless this tab has stored since. */
  const draftInHand = neverSavedDraftInHand(heldDraft);
  // This tab stored a newer draft: the held one is out of date and is dropped.
  const heldIsOld = Boolean(heldDraft) && draftInHand !== heldDraft;
  useEffect(() => {
    if (heldIsOld) setHeldDraft(null);
  }, [heldIsOld]);
  /** The held draft has waited with the editor gone: until then the editor that handed it over is still open. */
  const heldWaited = useRef(false);
  if (!heldDraft) heldWaited.current = false;
  else if (choosing) heldWaited.current = true;
  /** The editor left the page with a draft the browser couldn't store. */
  const holdUnstoredDraft = useCallback((unstored: KeptDraft) => {
    heldWaited.current = true;
    setHeldDraft(unstored);
  }, []);
  // Back at the new draft's address (the browser's Back or Forward, or the Strategies tab): the editor
  // opens the held draft as it was. Set as the page is drawn, because the editor reads it as it mounts.
  const backToHeldDraft =
    heldWaited.current && !heldIsOld && activeTab === "compose" && newDraft === "blank" && !routeStrategyIrId && !screenHandoff;
  if (backToHeldDraft && !draftToOpen.current) draftToOpen.current = heldDraft;
  useEffect(() => {
    // The editor has it now, and hands it back when it next leaves the page.
    if (backToHeldDraft) setHeldDraft(null);
  }, [backToHeldDraft]);
  const choosePath = (exampleId?: string | null) =>
    localePath(generateLocalePath, `${strategyPath(null)}?new=${CHOOSE}${exampleId ? `&example=${encodeURIComponent(exampleId)}` : ""}`);
  const openHowToBegin = (unstored: KeptDraft | null) => {
    // From a saved strategy the editor has none to hand over, and one already held stays held.
    if (unstored) setHeldDraft(unstored);
    navigate(choosePath());
  };
  const waitingDraft = showLanding ? draftInHand : null;
  // The editor the landing replaces keeps its last edits as it leaves, just after the landing is first
  // drawn; drawn again after that, the draft in hand is the one it left.
  const [editorLeft, setEditorLeft] = useState(false);
  useEffect(() => {
    let current = true;
    // After the editor's own microtask, which hands up a draft the browser couldn't store.
    queueMicrotask(() => {
      if (current) setEditorLeft(showLanding);
    });
    return () => {
      current = false;
    };
  }, [showLanding]);
  /** Opens `kept` as the new draft at `?new=blank`, in place of any that waited. */
  const openAsDraft = (kept: KeptDraft) => {
    setHeldDraft(null);
    draftToOpen.current = kept;
    navigateToStrategy(null);
  };
  /** The draft the last question named, as `canonical` text: agreeing discards that one only (#1366). */
  const namedDraft = useRef<string | null>(null);
  const discardForScreen = useRef<string | null>(null);
  /** Runs `then` at once, or when the person agrees to discard the waiting draft (#1359); keeping it changes nothing. */
  const beforeReplacingDraft = (from: "copy" | "blank", then: () => void) =>
    beforeReplacing(draftInHand, { from }, () => {
      namedDraft.current = draftInHand && canonical(draftInHand.doc);
      then();
    });
  /** A screen chosen on the page: asked about the same draft in hand, and sent on with the answer. */
  const startFromScreen = (query: V3Query, name: string) =>
    beforeReplacing(draftInHand, { from: "screen", screenName: name || "Screen" }, (answer) => {
      // "Use the screen in this draft" for a draft the browser couldn't store: the editor opens it, then takes the screen.
      if (answer === "use" && heldDraft && draftInHand === heldDraft) draftToOpen.current = heldDraft;
      discardForScreen.current = answer === "discard" && draftInHand ? canonical(draftInHand.doc) : null;
      setHeldDraft(null);
      onStartFromScreen?.(query, name, answer);
    });

  const handleEditInComposer = useCallback((run: BacktestRunSummary) => {
    const id = run.ir_id || run.run_id;
    setLoadedComposeSpec({
      ir_id: id,
      title: run.spec_title || "Strategy not recorded",
      alpha_type: run.alpha_type,
      universe_type: run.universe_type,
      risk_type: run.risk_type,
      portfolio_type: run.portfolio_type,
      execution_type: run.execution_type,
      symbols: run.symbols,
      is_template: false,
    });
    navigate(localePath(generateLocalePath, strategyPath(id)));
  }, [navigate, generateLocalePath]);

  const handleEditOptimizedInComposer = useCallback((irId: string, runPoint: any) => {
    setLoadedComposeSpec({
      ir_id: irId,
      title: "Optimized variant",
      notes: `Optimal variant from sweep. Sharpe: ${runPoint.sharpe_ratio?.toFixed(2)}, Return: ${((runPoint.total_return || 0) * 100).toFixed(1)}%`,
      algorithm_json: null,
      is_template: false,
    });
    navigate(localePath(generateLocalePath, strategyPath(irId)));
  }, [navigate, generateLocalePath]);

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-surface">
      {draftQuestion}
      {/* An open strategy has no first heading of its own, and the landing has one (#1654). */}
      {activeTab === "compose" && !showLanding ? <h1 className="sr-only">{TAB_NAMES.compose}</h1> : null}
      {showLanding ? (
        <StrategiesLanding
          onOpen={navigateToStrategy}
          choosing={choosing}
          draftKnown={editorLeft}
          readingId={search.get("example")}
          onRead={(exampleId) => navigate(choosePath(exampleId))}
          draft={waitingDraft}
          onContinue={() => waitingDraft && openAsDraft({ ...waitingDraft, focusName: true })}
          beforeReplacingDraft={beforeReplacingDraft}
          onOpenCopy={(doc) => {
            // The copy takes the place of the draft the person agreed to discard, only now that it is made.
            clearNewDraft(namedDraft.current);
            openAsDraft({ doc, savedAt: null });
          }}
          onUseScreen={startFromScreen}
          onOpenScreener={() => onTabChange("screens")}
          onStartBlank={() => {
            clearNewDraft(namedDraft.current);
            setHeldDraft(null);
            navigateToStrategy(null);
          }}
        />
      ) : activeTab === "compose" ? (
        <V3StrategyPanel
          // A new draft asked for by the address replaces the strategy a run was opened with (#1359).
          initialSpec={newDraft ? null : loadedComposeSpec}
          routeStrategyIrId={routeStrategyIrId}
          draftFrom={newDraft === "example" ? EXAMPLE_WALK_STRATEGY : null}
          onNavigateStrategy={navigateToStrategy}
          onNewStrategy={openHowToBegin}
          onLeaveWithUnstoredDraft={holdUnstoredDraft}
          exampleStart={(location.state as { exampleStart?: number } | null)?.exampleStart ?? null}
          discardForExample={discardForExample}
          discardForScreen={discardForScreen}
          draftToOpen={draftToOpen}
          screenHandoff={screenHandoff}
          onScreenHandoffDone={onScreenHandoffDone}
        />
      ) : activeTab === "runs" ? (
        <RunsTab
          onPromoteRun={handlePromoteRun}
          onEditInComposer={handleEditInComposer}
          compareRunIds={optimizerCompareRunIds}
        />
      ) : activeTab === "optimize" ? (
        <div className="flex-1 overflow-y-auto p-2.5 sm:p-4">
          <OptimizerView
            onJumpToRun={handleJumpToRun}
            onPromoteRun={handlePromoteRun}
            onEditInComposer={handleEditOptimizedInComposer}
            onCompareRuns={handleCompareRuns}
          />
        </div>
      ) : activeTab === "deploy" ? (
        <PromotePanel initialRunId={paperRunId} />
      ) : null}
    </div>
  );
}
