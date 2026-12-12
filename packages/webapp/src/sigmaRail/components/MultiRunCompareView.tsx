import { useQueries, useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { fetchBacktestReport, fetchMultiRunCompare } from "../api/backtests";
import type { BacktestRunSummary, MultiRunCompareRunItem } from "../types";
import { comparability, compareDifferences, compareRunLabel } from "../lib/compareWords";
import { formatMeasure } from "../lib/measures";
import { formatMoney, formatNumber } from "../lib/format";
import { EXPECTANCY_LABEL, expectancyWords } from "../lib/expectancyWords";
import { MultiEquityCurveChart } from "./MultiEquityCurveChart";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Badge } from "@sb/webapp-core/components/ui/badge";
import {
  Table as WorkspaceTable,
  TableBody as WorkspaceTableBody,
  TableCell as WorkspaceTableCell,
  TableHead as WorkspaceTableHead,
  TableHeader as WorkspaceTableHeader,
  TableRow as WorkspaceTableRow,
} from "@sb/webapp-core/components/ui/table";

const RUN_COLORS = [
  { stroke: "#38bdf8", bg: "bg-sky-500/20 text-sky-300 border-sky-500/40", hex: "#38bdf8" },
  { stroke: "#34d399", bg: "bg-emerald-500/20 text-emerald-300 border-emerald-500/40", hex: "#34d399" },
  { stroke: "#fbbf24", bg: "bg-amber-500/20 text-amber-300 border-amber-500/40", hex: "#fbbf24" },
  { stroke: "#c084fc", bg: "bg-purple-500/20 text-purple-300 border-purple-500/40", hex: "#c084fc" },
  { stroke: "#f87171", bg: "bg-rose-500/20 text-rose-300 border-rose-500/40", hex: "#f87171" },
  { stroke: "#94a3b8", bg: "bg-slate-500/20 text-slate-300 border-slate-500/40", hex: "#94a3b8" },
];


/** A ratio, two decimals with a true minus (#1003). */
function formatNum(val: number | null | undefined, digits = 2): string {
  return formatNumber(val, { digits });
}

/** Money to the cent (#1003). */
function formatDollar(val: number | null | undefined): string {
  return formatMoney(val, { digits: 2 });
}

export function MultiRunCompareView({
  runIds,
  summaries = [],
  onClose,
  onSelectRun,
}: {
  runIds: string[];
  /** The runs list's rows, for each run's strategy name, timing and revision (#868). */
  summaries?: BacktestRunSummary[];
  onClose: () => void;
  onSelectRun?: (runId: string) => void;
}) {
  const compareQuery = useQuery({
    queryKey: ["backtest-compare", ...runIds],
    queryFn: () => fetchMultiRunCompare(runIds),
    enabled: runIds.length > 0,
  });

  const runs = compareQuery.data?.runs ?? [];
  const byId = useMemo(() => Object.fromEntries(summaries.map((s) => [s.run_id, s])), [summaries]);
  const labels = useMemo(
    () => Object.fromEntries(runs.map((r) => [r.run_id, compareRunLabel(r, byId[r.run_id])])),
    [runs, byId],
  );
  const legend = useMemo(
    () => Object.fromEntries(Object.entries(labels).map(([id, l]) => [id, [l.name, l.timing].filter(Boolean).join(" · ")])),
    [labels],
  );
  // Each run's report says its costs (#865), shared with the run page's cache.
  const reportQueries = useQueries({
    queries: runIds.map((id) => ({ queryKey: ["backtest-report", id], queryFn: () => fetchBacktestReport(id), staleTime: 60_000 })),
  });
  const reports = Object.fromEntries(runIds.map((id, i) => [id, reportQueries[i]?.data]));
  // Runs over different periods, capital or costs aren't ranked: no winner's star (#868).
  const { comparable, reasons } = comparability(runs, reports);
  const differences = compareDifferences(runs, byId, reports);

  // Determine best value in each metric for subtle highlighting
  const bests = useMemo(() => {
    if (runs.length === 0 || !comparable) return {};
    const valid = (fn: (r: MultiRunCompareRunItem) => number | null | undefined) =>
      runs.map(fn).filter((v): v is number => v != null && !Number.isNaN(v));

    const maxRet = Math.max(...valid((r) => r.metrics.total_return));
    const maxSharpe = Math.max(...valid((r) => r.metrics.sharpe_ratio));
    // The smallest fall is best, whichever sign the server stores a drawdown with.
    const minDd = Math.min(...valid((r) => (r.metrics.max_drawdown == null ? null : Math.abs(r.metrics.max_drawdown))));
    const maxWinRate = Math.max(...valid((r) => r.metrics.win_rate));
    const maxProfitFactor = Math.max(...valid((r) => r.metrics.profit_factor));

    return { maxRet, maxSharpe, minDd, maxWinRate, maxProfitFactor };
  }, [runs, comparable]);

  if (compareQuery.isLoading) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center p-8 text-[12px] text-ink-muted">
        Loading the comparison…
      </div>
    );
  }

  if (compareQuery.isError || runs.length === 0) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center p-8 text-[12px] text-danger">
        {compareQuery.error ? (compareQuery.error as Error).message : "No run comparison data returned."}
        <Button
          type="button"
          onClick={onClose}
          className="mt-3"
          variant="outline"
          size="sm"
        >
          Back to the run
        </Button>
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col p-4 space-y-4">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-[14px] font-bold text-ink">Compare {runs.length} runs</h2>
          </div>
          <p className="mt-0.5 text-[11px] text-ink-muted">
            Each run's equity from the same start, and its results side by side.
          </p>
        </div>

        <Button type="button" onClick={onClose} variant="outline" size="sm">
          Close comparison
        </Button>
      </div>

      {!comparable ? (
        <p role="note" data-testid="compare-not-comparable" className="rounded border border-warn/40 bg-warn-soft px-3 py-2 text-[12px] text-warn">
          These runs can't be ranked against each other: {reasons.join(" and ")}. No result is marked best.
        </p>
      ) : null}

      <Card className="p-3.5 shadow-none" data-testid="compare-differences">
        <h4 className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">What differs</h4>
        {differences.length === 0 ? (
          <p className="mt-2 text-[12px] text-ink-muted">Same strategy, revision, timing, period, starting capital and costs.</p>
        ) : (
          <dl className="mt-2 space-y-1.5 text-[12px]">
            {differences.map((row) => (
              <div key={row.label} className="flex flex-wrap gap-x-3">
                <dt className="w-36 shrink-0 text-ink-muted">{row.label}</dt>
                <dd className="flex min-w-0 flex-wrap gap-x-3 text-ink">
                  {row.values.map((value, i) => (
                    <span key={i} className="inline-flex items-center gap-1">
                      <span className="inline-block h-2 w-2 rounded-full" style={{ backgroundColor: RUN_COLORS[i % RUN_COLORS.length].hex }} />
                      {value}
                    </span>
                  ))}
                </dd>
              </div>
            ))}
          </dl>
        )}
      </Card>

      <MultiEquityCurveChart runs={runs} labels={legend} />

      {/* Side-by-Side Comparative Scorecard Table */}
      <Card className="p-3.5 shadow-none">
        <h4 className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">
          Results
        </h4>

        <div className="mt-3 space-y-3 md:hidden">
          {runs.map((run, index) => {
            const color = RUN_COLORS[index % RUN_COLORS.length];
            const metrics = [
              ["Total return", formatMeasure("total_return", run.metrics.total_return)],
              ["Annual return", formatMeasure("annual_return", run.metrics.annual_return)],
              ["Sharpe ratio", formatNum(run.metrics.sharpe_ratio)],
              ["Sortino ratio", formatNum(run.metrics.sortino_ratio)],
              ["Max drawdown", formatMeasure("max_drawdown", run.metrics.max_drawdown)],
              ["Win rate", formatMeasure("win_rate", run.metrics.win_rate)],
              ["Profit factor", formatNum(run.metrics.profit_factor)],
              [EXPECTANCY_LABEL, run.metrics.expectancy == null ? "—" : expectancyWords(run.metrics.expectancy)],
              ["Trades / orders", `${run.metrics.total_trades ?? "—"} / ${run.metrics.total_orders ?? "—"}`],
              ["Execution fees", formatDollar(run.metrics.total_fees)],
              ["Win / loss streak", `${run.metrics.max_consecutive_wins ?? "—"} / ${run.metrics.max_consecutive_losses ?? "—"}`],
            ];
            return (
              <Card key={run.run_id} className="p-3 shadow-none">
                <div className="flex min-w-0 items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="inline-block h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: color.hex }} />
                      <Button type="button" variant="link" size="sm" className="h-auto min-w-0 justify-start whitespace-normal p-0 text-left" onClick={() => onSelectRun?.(run.run_id)} title={`Open run ${run.run_id}`}>
                        {labels[run.run_id]?.name}
                      </Button>
                    </div>
                    <p className="mt-1 text-[11px] text-muted-foreground">
                      {[labels[run.run_id]?.timing, labels[run.run_id]?.date && `ran ${labels[run.run_id]?.date}`].filter(Boolean).join(" · ")}
                    </p>
                  </div>
                  <Badge variant="secondary" className="shrink-0">Run {index + 1}</Badge>
                </div>
                <p className="mt-2 text-[11px] text-muted-foreground">
                  {run.period_start || "—"} → {run.period_end || "—"}
                </p>
                <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-2 border-t pt-3">
                  {metrics.map(([label, value]) => (
                    <div key={label} className="min-w-0">
                      <dt className="text-[10px] text-muted-foreground">{label}</dt>
                      <dd className="mt-0.5 truncate font-mono text-xs font-medium tabular-nums text-foreground" title={value}>{value}</dd>
                    </div>
                  ))}
                </dl>
              </Card>
            );
          })}
        </div>

        <div className="mt-3 hidden overflow-x-auto md:block">
          <WorkspaceTable className="w-full text-left text-[11px]">
            <WorkspaceTableHeader>
              <WorkspaceTableRow className="border-b border-line bg-surface-sunk text-ink-faint">
                <WorkspaceTableHead className="px-3 py-2 font-semibold">Metric</WorkspaceTableHead>
                {runs.map((r, i) => {
                  const color = RUN_COLORS[i % RUN_COLORS.length];
                  return (
                    <WorkspaceTableHead key={r.run_id} className="px-3 py-2">
                      <div className="flex items-center gap-1.5">
                        <span
                          className="inline-block h-2 w-2 rounded-full"
                          style={{ backgroundColor: color.hex }}
                        />
                        <Button
                          type="button"
                          onClick={() => onSelectRun && onSelectRun(r.run_id)}
                          variant="link"
                          size="sm"
                          className="h-auto justify-start whitespace-normal p-0 text-left font-bold text-ink"
                          title={`Open run ${r.run_id}`}
                        >
                          {labels[r.run_id]?.name}
                        </Button>
                      </div>
                      <div className="mt-0.5 text-[10px] font-normal text-ink-muted">
                        {[labels[r.run_id]?.timing, labels[r.run_id]?.date && `ran ${labels[r.run_id]?.date}`].filter(Boolean).join(" · ")}
                      </div>
                    </WorkspaceTableHead>
                  );
                })}
              </WorkspaceTableRow>
            </WorkspaceTableHeader>
            <WorkspaceTableBody className="divide-y divide-line/60 font-mono">
              {/* Period */}
              <WorkspaceTableRow className="hover:bg-surface-sunk/40">
                <WorkspaceTableCell className="px-3 py-1.5 font-sans font-medium text-ink-muted">Period</WorkspaceTableCell>
                {runs.map((r) => (
                  <WorkspaceTableCell key={r.run_id} className="px-3 py-1.5 text-[10.5px] text-ink-muted">
                    {r.period_start || "—"} → {r.period_end || "—"}
                  </WorkspaceTableCell>
                ))}
              </WorkspaceTableRow>

              {/* Total Return */}
              <WorkspaceTableRow className="hover:bg-surface-sunk/40">
                <WorkspaceTableCell className="px-3 py-1.5 font-sans font-medium text-ink-muted">Total Return</WorkspaceTableCell>
                {runs.map((r) => {
                  const isBest = r.metrics.total_return != null && r.metrics.total_return === bests.maxRet;
                  return (
                    <WorkspaceTableCell key={r.run_id} className={`px-3 py-1.5 font-bold tabular-nums ${
                      isBest ? "text-emerald-400 bg-emerald-500/10" : r.metrics.total_return && r.metrics.total_return >= 0 ? "text-emerald-300" : "text-rose-400"
                    }`}>
                      {formatMeasure("total_return", r.metrics.total_return)} {isBest ? "★" : ""}
                    </WorkspaceTableCell>
                  );
                })}
              </WorkspaceTableRow>

              {/* Annual Return */}
              <WorkspaceTableRow className="hover:bg-surface-sunk/40">
                <WorkspaceTableCell className="px-3 py-1.5 font-sans font-medium text-ink-muted">Annual Return</WorkspaceTableCell>
                {runs.map((r) => (
                  <WorkspaceTableCell key={r.run_id} className="px-3 py-1.5 tabular-nums text-ink">
                    {formatMeasure("annual_return", r.metrics.annual_return)}
                  </WorkspaceTableCell>
                ))}
              </WorkspaceTableRow>

              {/* Sharpe Ratio */}
              <WorkspaceTableRow className="hover:bg-surface-sunk/40">
                <WorkspaceTableCell className="px-3 py-1.5 font-sans font-medium text-ink-muted">Sharpe Ratio</WorkspaceTableCell>
                {runs.map((r) => {
                  const isBest = r.metrics.sharpe_ratio != null && r.metrics.sharpe_ratio === bests.maxSharpe;
                  return (
                    <WorkspaceTableCell key={r.run_id} className={`px-3 py-1.5 tabular-nums ${isBest ? "font-bold text-ink bg-surface-sunk" : "text-ink"}`}>
                      {formatNum(r.metrics.sharpe_ratio)} {isBest ? "★" : ""}
                    </WorkspaceTableCell>
                  );
                })}
              </WorkspaceTableRow>

              {/* Sortino Ratio */}
              <WorkspaceTableRow className="hover:bg-surface-sunk/40">
                <WorkspaceTableCell className="px-3 py-1.5 font-sans font-medium text-ink-muted">Sortino Ratio</WorkspaceTableCell>
                {runs.map((r) => (
                  <WorkspaceTableCell key={r.run_id} className="px-3 py-1.5 tabular-nums text-ink">
                    {formatNum(r.metrics.sortino_ratio)}
                  </WorkspaceTableCell>
                ))}
              </WorkspaceTableRow>

              {/* Max Drawdown */}
              <WorkspaceTableRow className="hover:bg-surface-sunk/40">
                <WorkspaceTableCell className="px-3 py-1.5 font-sans font-medium text-ink-muted">Max Drawdown</WorkspaceTableCell>
                {runs.map((r) => {
                  const isBest = r.metrics.max_drawdown != null && Math.abs(r.metrics.max_drawdown) === bests.minDd;
                  return (
                    <WorkspaceTableCell key={r.run_id} className={`px-3 py-1.5 tabular-nums ${isBest ? "font-bold text-emerald-400 bg-emerald-500/10" : "text-warn"}`}>
                      {formatMeasure("max_drawdown", r.metrics.max_drawdown)} {isBest ? "★" : ""}
                    </WorkspaceTableCell>
                  );
                })}
              </WorkspaceTableRow>

              {/* Win Rate */}
              <WorkspaceTableRow className="hover:bg-surface-sunk/40">
                <WorkspaceTableCell className="px-3 py-1.5 font-sans font-medium text-ink-muted">Win Rate</WorkspaceTableCell>
                {runs.map((r) => {
                  const isBest = r.metrics.win_rate != null && r.metrics.win_rate === bests.maxWinRate;
                  return (
                    <WorkspaceTableCell key={r.run_id} className={`px-3 py-1.5 tabular-nums ${isBest ? "font-bold text-emerald-400 bg-emerald-500/10" : "text-ink"}`}>
                      {formatMeasure("win_rate", r.metrics.win_rate)} {isBest ? "★" : ""}
                    </WorkspaceTableCell>
                  );
                })}
              </WorkspaceTableRow>

              {/* Profit Factor */}
              <WorkspaceTableRow className="hover:bg-surface-sunk/40">
                <WorkspaceTableCell className="px-3 py-1.5 font-sans font-medium text-ink-muted">Profit Factor</WorkspaceTableCell>
                {runs.map((r) => (
                  <WorkspaceTableCell key={r.run_id} className="px-3 py-1.5 tabular-nums text-ink">
                    {formatNum(r.metrics.profit_factor)}
                  </WorkspaceTableCell>
                ))}
              </WorkspaceTableRow>

              {/* Expectancy */}
              <WorkspaceTableRow className="hover:bg-surface-sunk/40">
                <WorkspaceTableCell className="px-3 py-1.5 font-sans font-medium text-ink-muted">{EXPECTANCY_LABEL}</WorkspaceTableCell>
                {runs.map((r) => (
                  <WorkspaceTableCell key={r.run_id} className={`px-3 py-1.5 tabular-nums ${(r.metrics.expectancy ?? 0) < 0 ? "text-rose-400" : "text-emerald-400"}`}>
                    {r.metrics.expectancy != null ? expectancyWords(r.metrics.expectancy) : "—"}
                  </WorkspaceTableCell>
                ))}
              </WorkspaceTableRow>

              {/* Total Trades / Orders */}
              <WorkspaceTableRow className="hover:bg-surface-sunk/40">
                <WorkspaceTableCell className="px-3 py-1.5 font-sans font-medium text-ink-muted">Total Trades / Orders</WorkspaceTableCell>
                {runs.map((r) => (
                  <WorkspaceTableCell key={r.run_id} className="px-3 py-1.5 tabular-nums text-ink">
                    {r.metrics.total_trades ?? "—"} trades · {r.metrics.total_orders ?? "—"} orders
                  </WorkspaceTableCell>
                ))}
              </WorkspaceTableRow>

              {/* Total Execution Fees */}
              <WorkspaceTableRow className="hover:bg-surface-sunk/40">
                <WorkspaceTableCell className="px-3 py-1.5 font-sans font-medium text-ink-muted">Total Fees ($)</WorkspaceTableCell>
                {runs.map((r) => (
                  <WorkspaceTableCell key={r.run_id} className="px-3 py-1.5 tabular-nums text-ink-muted">
                    {formatDollar(r.metrics.total_fees)}
                  </WorkspaceTableCell>
                ))}
              </WorkspaceTableRow>

              {/* Max Streaks */}
              <WorkspaceTableRow className="hover:bg-surface-sunk/40">
                <WorkspaceTableCell className="px-3 py-1.5 font-sans font-medium text-ink-muted">Max Win / Loss Streak</WorkspaceTableCell>
                {runs.map((r) => (
                  <WorkspaceTableCell key={r.run_id} className="px-3 py-1.5 tabular-nums text-ink">
                    <span className="text-emerald-400">{r.metrics.max_consecutive_wins ?? "—"}W</span>
                    <span className="text-ink-faint"> · </span>
                    <span className="text-rose-400">{r.metrics.max_consecutive_losses ?? "—"}L</span>
                  </WorkspaceTableCell>
                ))}
              </WorkspaceTableRow>
            </WorkspaceTableBody>
          </WorkspaceTable>
        </div>
      </Card>
    </div>
  );
}
