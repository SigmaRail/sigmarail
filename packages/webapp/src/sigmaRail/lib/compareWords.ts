import { versionCell } from "./versionWords";
import type { BacktestReport, BacktestRunSummary, MultiRunCompareRunItem } from "../types";
import { costsPhrase } from "../components/RunVerdict";
import { tradingCostsLine } from "./costWords";
import { formatMeasure } from "./measures";
import { runTimeLabel, runTiming } from "./runListWords";

/** A compared run's label (#868): its strategy's name, when it ran and its timing. */
export function compareRunLabel(run: MultiRunCompareRunItem, summary: BacktestRunSummary | undefined) {
  return {
    name: summary?.spec_title || "Strategy not recorded",
    date: runTimeLabel(run.run_timestamp ?? summary?.run_timestamp) ?? null,
    timing: runTiming(summary?.schedule) ?? null,
  };
}

const period = (run: MultiRunCompareRunItem) => `${run.period_start || "—"} → ${run.period_end || "—"}`;
const capital = (run: MultiRunCompareRunItem) =>
  run.metrics.start_equity != null ? formatMeasure("start_equity", run.metrics.start_equity) : "not recorded";
const allSame = (values: string[]) => values.every((v) => v === values[0]);

/**
 * Whether the runs can be ranked against each other (#868): not when their periods or starting
 * capital differ. The reasons are said at the top, and no metric gets a winner's star.
 */
export function comparability(
  runs: MultiRunCompareRunItem[],
  reports: Record<string, BacktestReport | undefined> = {},
): { comparable: boolean; reasons: string[] } {
  const reasons: string[] = [];
  if (!allSame(runs.map(period))) reasons.push("they cover different periods");
  if (!allSame(runs.map(capital))) reasons.push("they start with different capital");
  // Costs count only once every run's report is read: an unread one isn't a difference (#868).
  const costs = runs.map((r) => reports[r.run_id]);
  if (costs.every(Boolean) && !allSame(costs.map((r) => costsPhrase(r!)))) reasons.push("their costs differ");
  return { comparable: reasons.length === 0, reasons };
}

export type CompareDifference = { label: string; values: string[] };

/**
 * What differs between the compared runs (#868): strategy, revision, timing, period and starting
 * capital, each listed only when it differs.
 */
export function compareDifferences(
  runs: MultiRunCompareRunItem[],
  summaries: Record<string, BacktestRunSummary | undefined>,
  reports: Record<string, BacktestReport | undefined> = {},
): CompareDifference[] {
  const costRows: CompareDifference[] = runs.every((r) => reports[r.run_id])
    ? [
        { label: "Costs", values: runs.map((r) => costsPhrase(reports[r.run_id]!)) },
        { label: "Trading costs", values: runs.map((r) => tradingCostsLine(reports[r.run_id]!)?.line ?? "not stated") },
      ]
    : [];
  const rows: CompareDifference[] = [
    { label: "Strategy", values: runs.map((r) => summaries[r.run_id]?.spec_title || "not recorded") },
    {
      // One word for a hash: a version, by when it was saved (#1004, #1035).
      label: "Version",
      values: runs.map((r) => versionCell(summaries[r.run_id]?.ir_content_saved_at, summaries[r.run_id]?.ir_content_hash)),
    },
    { label: "Timing", values: runs.map((r) => runTiming(summaries[r.run_id]?.schedule) ?? "not recorded") },
    { label: "Period", values: runs.map(period) },
    { label: "Starting capital", values: runs.map(capital) },
    ...costRows,
  ];
  return rows.filter((row) => !allSame(row.values));
}
