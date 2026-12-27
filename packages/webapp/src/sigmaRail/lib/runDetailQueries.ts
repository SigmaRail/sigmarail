import type { FetchQueryOptions, QueryClient, QueryKey } from "@tanstack/react-query";
import {
  fetchRunArtifacts,
  fetchRunAssetAllocation,
  fetchRunBenchmarkComparison,
  fetchRunClosedTrades,
  fetchRunDaySnapshots,
  fetchRunDrawdowns,
  fetchRunEquityCurve,
  fetchRunMonthlyReturns,
  fetchRunOrders,
  fetchRunPortfolioExposure,
  fetchRunRollingStats,
  fetchRunTradeAnalytics,
} from "../api/backtests";

// One definition per run-report request (#604). The panels use these, and the run page starts
// them as soon as it knows the run id, alongside the report rather than after it. A finished
// run's results don't change, so a fetched answer stays fresh for a while and a panel that
// mounts after the prefetch reuses it instead of asking again.
const RUN_DETAIL_STALE_MS = 5 * 60_000;

type AnyRunQuery = FetchQueryOptions<unknown, Error, unknown, QueryKey>;

export const DEFAULT_BENCHMARK = "SPY";
export const RUN_ORDERS_LIMIT = 2000;
const RUN_CLOSED_TRADES_LIMIT = 500;

export const runEquityQuery = (runId: string) => ({
  queryKey: ["backtest-equity", runId] as const,
  queryFn: () => fetchRunEquityCurve(runId),
  staleTime: RUN_DETAIL_STALE_MS,
});

// Order events: two or more per order, so the log reads as many as the trade chart does (#578).
export const runOrdersQuery = (runId: string) => ({
  queryKey: ["backtest-orders", runId, RUN_ORDERS_LIMIT] as const,
  queryFn: () => fetchRunOrders(runId, RUN_ORDERS_LIMIT),
  staleTime: RUN_DETAIL_STALE_MS,
});

// One ticker's own order events (#1569): the server picks the ticker before it applies the limit,
// so events late in a long run are found. The ticker is in the key, apart from the run's list.
export const runTickerOrdersQuery = (runId: string, ticker: string) => ({
  queryKey: ["backtest-orders", runId, RUN_ORDERS_LIMIT, ticker] as const,
  queryFn: () => fetchRunOrders(runId, RUN_ORDERS_LIMIT, { symbol: ticker }),
  staleTime: RUN_DETAIL_STALE_MS,
});

export const runClosedTradesQuery = (runId: string) => ({
  queryKey: ["backtest-closed-trades", runId] as const,
  queryFn: () => fetchRunClosedTrades(runId, RUN_CLOSED_TRADES_LIMIT),
  staleTime: RUN_DETAIL_STALE_MS,
});

export const runMonthlyReturnsQuery = (runId: string) => ({
  queryKey: ["backtest-monthly-returns", runId] as const,
  queryFn: () => fetchRunMonthlyReturns(runId),
  staleTime: RUN_DETAIL_STALE_MS,
});

export const runTradeAnalyticsQuery = (runId: string) => ({
  queryKey: ["backtest-trade-analytics", runId] as const,
  queryFn: () => fetchRunTradeAnalytics(runId),
  staleTime: RUN_DETAIL_STALE_MS,
});

export const runArtifactsQuery = (runId: string) => ({
  queryKey: ["backtest-artifacts", runId] as const,
  queryFn: () => fetchRunArtifacts(runId),
  staleTime: RUN_DETAIL_STALE_MS,
});

export const runDaySnapshotsQuery = (runId: string) => ({
  queryKey: ["backtest-day-snapshots", runId] as const,
  queryFn: () => fetchRunDaySnapshots(runId),
  staleTime: RUN_DETAIL_STALE_MS,
});

export const runDrawdownsQuery = (runId: string) => ({
  queryKey: ["run-drawdowns", runId] as const,
  queryFn: () => fetchRunDrawdowns(runId),
  staleTime: RUN_DETAIL_STALE_MS,
});

export const runBenchmarkComparisonQuery = (runId: string, benchmark: string = DEFAULT_BENCHMARK) => ({
  queryKey: ["benchmark-comparison", runId, benchmark] as const,
  queryFn: () => fetchRunBenchmarkComparison(runId, benchmark),
  staleTime: RUN_DETAIL_STALE_MS,
});

export const runRollingStatsQuery = (runId: string) => ({
  queryKey: ["backtest-rolling-stats", runId] as const,
  queryFn: () => fetchRunRollingStats(runId),
  staleTime: RUN_DETAIL_STALE_MS,
});

export const runExposureQuery = (runId: string) => ({
  queryKey: ["backtest-portfolio-exposure", runId] as const,
  queryFn: () => fetchRunPortfolioExposure(runId),
  staleTime: RUN_DETAIL_STALE_MS,
});

export const runAssetAllocationQuery = (runId: string) => ({
  queryKey: ["backtest-asset-allocation", runId] as const,
  queryFn: () => fetchRunAssetAllocation(runId),
  staleTime: RUN_DETAIL_STALE_MS,
});

/** What the report panel asks for whichever section is open. */
export const reportPanelQueries = (runId: string): AnyRunQuery[] => [
  runMonthlyReturnsQuery(runId),
  runTradeAnalyticsQuery(runId),
  runArtifactsQuery(runId),
  runOrdersQuery(runId),
  runClosedTradesQuery(runId),
  runDaySnapshotsQuery(runId),
];

/** What the overview section's panels ask for. */
export const overviewPanelQueries = (runId: string): AnyRunQuery[] => [
  runBenchmarkComparisonQuery(runId),
  runDrawdownsQuery(runId),
  runEquityQuery(runId),
  runAssetAllocationQuery(runId),
  runExposureQuery(runId),
  runRollingStatsQuery(runId),
];

/**
 * Start a run page's detail requests now, without waiting for the report to answer first.
 * Before #604 the panels mounted only once the report arrived, so every detail request queued
 * behind it.
 */
export function prefetchRunDetails(queryClient: QueryClient, runId: string, overview: boolean, v3 = false): void {
  const queries = overview
    ? [...reportPanelQueries(runId), ...overviewPanelQueries(runId)]
    : reportPanelQueries(runId);
  // A version 3 run's decisions are read from its record (#1212); it has no day snapshots to read.
  const daySnapshots = runDaySnapshotsQuery(runId).queryKey[0];
  for (const query of v3 ? queries.filter((q) => q.queryKey[0] !== daySnapshots) : queries) {
    void queryClient.prefetchQuery(query);
  }
}

/**
 * Drop whatever was read for a run before it finished (#922). An answer read while the run was
 * queued or running says no orders and no trades; kept for RUN_DETAIL_STALE_MS, it would hide the
 * finished run's orders until a reload.
 */
export function forgetRunDetails(queryClient: QueryClient, runId: string): void {
  const keys = new Set(
    [...reportPanelQueries(runId), ...overviewPanelQueries(runId)].map((query) => String(query.queryKey[0])),
  );
  queryClient.removeQueries({ predicate: (query) => keys.has(String(query.queryKey[0])) && query.queryKey[1] === runId });
}
