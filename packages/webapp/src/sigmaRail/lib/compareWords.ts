import type { BacktestReport, BacktestRunSummary, MultiRunCompareRunItem } from "../types";
import { costsPhrase } from "../components/RunVerdict";
import { tradingCostsLine } from "./costWords";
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
  run.metrics.start_equity != null ? `$${Math.round(run.metrics.start_equity).toLocaleString("en-US")}` : "not recorded";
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
      label: "Strategy revision",
      values: runs.map((r) => {
        const hash = summaries[r.run_id]?.ir_content_hash;
        return hash ? `#${hash.slice(0, 8)}` : "not recorded";
      }),
    },
    { label: "Timing", values: runs.map((r) => runTiming(summaries[r.run_id]?.schedule) ?? "not recorded") },
    { label: "Period", values: runs.map(period) },
    { label: "Starting capital", values: runs.map(capital) },
    ...costRows,
  ];
  return rows.filter((row) => !allSame(row.values));
}

/** A return with its sign: "+12.00%", "−3.10%". */
export function signedPct(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  const pct = value * 100;
  return `${pct < 0 ? "−" : "+"}${Math.abs(pct).toFixed(2)}%`;
}

/** A drawdown reads as a loss (#868): "−17.90%", whichever sign the server stores. */
export function lossPct(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  const pct = Math.abs(value * 100);
  return pct === 0 ? "0.00%" : `−${pct.toFixed(2)}%`;
}

/** A share with no sign: a win rate is never "+40.00%". */
export function plainPct(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  return `${(value * 100).toFixed(2)}%`;
}
