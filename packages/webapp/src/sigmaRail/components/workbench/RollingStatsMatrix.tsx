import { formatNumber } from "../../lib/format";
import {
  Table as WorkspaceTable,
  TableBody as WorkspaceTableBody,
  TableCell as WorkspaceTableCell,
  TableHead as WorkspaceTableHead,
  TableHeader as WorkspaceTableHeader,
  TableRow as WorkspaceTableRow,
} from "@sb/webapp-core/components/ui/table";
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@sb/webapp-core/components/ui/select";
import { runRollingStatsQuery } from "../../lib/runDetailQueries";
import type { RollingStatsResponse } from "../../types";
import { PanelState, panelStatus, type PanelStatus } from "../PanelState";

type MetricKey = "sharpe" | "win_rate" | "volatility" | "beta";

const METRICS: Array<{ key: MetricKey; label: string; suffix: string; color: string }> = [
  { key: "sharpe", label: "Rolling Sharpe (4% risk-free)", suffix: "", color: "#10b981" },
  { key: "win_rate", label: "Up sessions", suffix: "%", color: "#38bdf8" },
  { key: "volatility", label: "Rolling Volatility (Ann.)", suffix: "%", color: "#fbbf24" },
  { key: "beta", label: "Rolling Market Beta (vs SPY)", suffix: "", color: "#a855f7" },
];

/**
 * A matrix cell (#598): the served value, or "not recorded" when the window has none (a window
 * longer than the run, a session without equity or benchmark, or a flat window for Sharpe and beta).
 */
export function rollingCell(row: Record<string, unknown> | null | undefined, window: string): string {
  const value = row?.[window];
  if (value == null || value === "" || value === "—") return "not recorded";
  // A served ratio ("-3", 0.35) reads with two decimals and a true minus (#1003); a served
  // percent ("28.6%") keeps its digits and gets the true minus.
  if (typeof value === "number" || /^-?\d+(\.\d+)?$/.test(String(value))) {
    return formatNumber(Number(value), { digits: 2 });
  }
  return String(value).replace(/^-(?=\d)/, "\u2212");
}

/**
 * The 1M trendline as polyline segments over the sessions that have a window, placed by session
 * so a gap (a session with no value, e.g. Sharpe in a flat stretch) stays a gap instead of being
 * joined up and shifting later points. Null when fewer than two values.
 */
export function sparklineSegments(
  values: Array<number | null>,
  w = 320,
  h = 50,
  pad = 4,
): { segments: string[]; min: number; max: number; count: number } | null {
  const first = values.findIndex((v) => v != null);
  if (first < 0) return null;
  let last = values.length - 1;
  while (values[last] == null) last -= 1;
  const span = values.slice(first, last + 1);
  const present = span.filter((v): v is number => v != null);
  if (present.length < 2) return null;
  const min = Math.min(...present);
  const max = Math.max(...present);
  const range = max - min || 1;
  const segments: string[] = [];
  let current: string[] = [];
  span.forEach((val, i) => {
    if (val == null) {
      if (current.length) segments.push(current.join(" "));
      current = [];
      return;
    }
    const x = pad + (span.length > 1 ? i / (span.length - 1) : 0) * (w - pad * 2);
    const y = h - pad - ((val - min) / range) * (h - pad * 2);
    current.push(`${x.toFixed(1)},${y.toFixed(1)}`);
  });
  if (current.length) segments.push(current.join(" "));
  return { segments, min, max, count: present.length };
}

/** Why there are no rolling statistics, by the served reason. */
const MISSING: Partial<Record<NonNullable<RollingStatsResponse["reason"]>, string>> = {
  no_run_equity: "Rolling statistics can't be calculated because this run's equity history isn't available.",
  no_benchmark_prices:
    "Rolling statistics can't be calculated because there aren't enough usable SPY prices for the run's period.",
  too_few_sessions: "Rolling statistics need at least 5 sessions that the run and SPY have in common. This run has fewer.",
};

export function RollingStatsMatrix({ runId }: { runId: string }) {
  const [selectedMetric, setSelectedMetric] = useState<MetricKey>("sharpe");

  const query = useQuery({
    ...runRollingStatsQuery(runId),
    enabled: Boolean(runId),
  });
  const data = query.data;

  const matrix = data?.summary_matrix;
  const series = data?.rolling_series ?? [];

  const currentMetric = METRICS.find((m) => m.key === selectedMetric) || METRICS[0];

  // Mini sparkline data for 1M window; a session without a value breaks the line (#598 review).
  const sparklineData = useMemo(
    () =>
      sparklineSegments(
        series.map((p) => {
          const val = p[`${selectedMetric}_1M`];
          return typeof val === "number" ? val : null;
        }),
      ),
    [series, selectedMetric],
  );

  const what = "the rolling statistics";
  const requested = panelStatus(query, { what });
  const missing = data?.reason ? MISSING[data.reason] : undefined;
  const status: PanelStatus =
    requested.kind !== "ready" || (matrix && !data?.reason)
      ? requested
      : missing
        ? { kind: "empty", text: missing }
        : { kind: "failed", what, error: null, onRetry: () => void query.refetch(), retrying: query.isFetching };

  if (status.kind !== "ready") {
    return (
      <div className="rounded border border-line bg-surface p-3.5">
        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">Rolling Statistics Matrix</h3>
        <PanelState size="inline" className="mt-2" testId="rolling-stats-state" status={status} />
      </div>
    );
  }

  return (
    <div className="rounded border border-line bg-surface p-3.5">
      {/* Header & Metric Dropdown */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2.5">
        <div>
          <h3 className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">
            Rolling Statistics Matrix
          </h3>
          <p className="mt-0.5 text-[11px] text-ink-muted">
            The latest 1, 3 and 6 month windows of daily returns. A window longer than the run is not recorded.
          </p>
        </div>

        {/* Metric Switcher */}
        <Select value={selectedMetric} onValueChange={(value) => setSelectedMetric(value as MetricKey)}>
          <SelectTrigger aria-label="Rolling statistic" className="w-full sm:w-64">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
          {METRICS.map((m) => (
            <SelectItem key={m.key} value={m.key}>
              {m.label}
            </SelectItem>
          ))}
          </SelectContent>
        </Select>
      </div>

      {/* Main Grid: Matrix Table on Left, Sparkline on Right */}
      <div className="mt-3 grid gap-3 lg:grid-cols-12 items-center">
        {/* Rolling Horizon Table (7 cols) */}
        <div className="lg:col-span-7 overflow-x-auto">
          <WorkspaceTable className="w-full text-left font-mono text-[11px]">
            <WorkspaceTableHeader>
              <WorkspaceTableRow className="border-b border-line/60 text-ink-faint text-[10px]">
                <WorkspaceTableHead className="pb-1.5 font-medium">Metric</WorkspaceTableHead>
                <WorkspaceTableHead className="pb-1.5 text-center font-medium">1 month (21 sessions)</WorkspaceTableHead>
                <WorkspaceTableHead className="pb-1.5 text-center font-medium">3 months (63 sessions)</WorkspaceTableHead>
                <WorkspaceTableHead className="pb-1.5 text-center font-medium">6 months (126 sessions)</WorkspaceTableHead>
              </WorkspaceTableRow>
            </WorkspaceTableHeader>
            <WorkspaceTableBody className="divide-y divide-line/30">
              {METRICS.map((m) => {
                const row = matrix ? matrix[m.key] : null;
                const isSelected = m.key === selectedMetric;
                return (
                  <WorkspaceTableRow
                    key={m.key}
                    onClick={() => setSelectedMetric(m.key)}
                    className={`cursor-pointer transition-colors ${
                      isSelected ? "bg-accent/10 font-bold" : "hover:bg-surface-sunk/60"
                    }`}
                  >
                    <WorkspaceTableCell className="py-2 text-ink flex items-center gap-1.5">
                      <span
                        className="inline-block h-2 w-2 rounded-full"
                        style={{ backgroundColor: m.color }}
                      />
                      <span>{m.label}</span>
                    </WorkspaceTableCell>
                    <WorkspaceTableCell className="py-2 text-center text-ink">
                      {rollingCell(row, "1M")}
                    </WorkspaceTableCell>
                    <WorkspaceTableCell className="py-2 text-center text-ink-muted">
                      {rollingCell(row, "3M")}
                    </WorkspaceTableCell>
                    <WorkspaceTableCell className="py-2 text-center text-ink-muted">
                      {rollingCell(row, "6M")}
                    </WorkspaceTableCell>
                  </WorkspaceTableRow>
                );
              })}
            </WorkspaceTableBody>
          </WorkspaceTable>
        </div>

        {/* Rolling Sparkline Visualizer (5 cols) */}
        <div className="lg:col-span-5 rounded border border-line/70 bg-surface-sunk p-2.5">
          <div className="flex items-center justify-between text-[10px] font-mono text-ink-faint">
            <span className="font-semibold text-ink">{currentMetric.label}: 1-month trend</span>
            {sparklineData ? (
              <span>
                Range {formatNumber(sparklineData.min, { digits: 2 })} → {formatNumber(sparklineData.max, { digits: 2 })}
              </span>
            ) : null}
          </div>

          <div className="mt-1.5">
            {sparklineData ? (
              <svg viewBox="0 0 320 50" className="w-full overflow-visible">
                {sparklineData.segments.map((points, i) => (
                  <polyline
                    key={i}
                    points={points}
                    fill="none"
                    stroke={currentMetric.color}
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                ))}
              </svg>
            ) : (
              <div className="flex h-12 items-center justify-center text-[10.5px] text-ink-faint">
                Trendline requires multiple rolling periods
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
