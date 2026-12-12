import { useMemo } from "react";
import { NOT_RECORDED_HOVER, notRecordedLabel, useMeasureTerms } from "../lib/measures";
import type { BacktestReport } from "../types";
import { formatMetricValue, metricLabel, shownMetricEntries } from "./metricWords";
import { PanelState } from "./PanelState";
import { annualReturnLabel, metricDefinition, sessionAnnualisedLabel, WIN_RATE_BASIS } from "./RunVerdict";

/**
 * Measures against the benchmark: the benchmark panel on the same page computes and shows them
 * for the chosen ticker, so the grid leaves them out rather than say "not recorded" above them
 * (designer, #1003).
 */
export const BENCHMARK_PANEL_MEASURES = new Set(["alpha", "beta", "information_ratio"]);

/**
 * The run report's Metrics grid (#577): each served metric under the measures table's name and
 * format (#1003). Its names are the served glossary's, so it waits for the glossary rather than
 * show a name that changes after its number.
 */
export function MetricsGrid({ report }: { report: BacktestReport }) {
  const entries = useMemo(
    () =>
      shownMetricEntries(report.metrics as Record<string, number | null | undefined> | undefined).filter(
        ([key]) => !BENCHMARK_PANEL_MEASURES.has(key),
      ),
    [report.metrics],
  );
  const terms = useMeasureTerms();
  const benchmarkTicker = (report.metric_metadata?.benchmark as { ticker?: string | null } | undefined)?.ticker ?? null;
  if (entries.length === 0) return null;
  return (
    <section className="mb-4">
      <h3 className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">Metrics</h3>
      {terms == null ? (
        <PanelState size="inline" testId="metrics-state" status={{ kind: "loading", what: "the metrics" }} />
      ) : (
        <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
          {entries.map(([key, value]) => {
            const label =
              key === "annual_return" ? annualReturnLabel(report) : (sessionAnnualisedLabel(report, key) ?? metricLabel(key, terms, benchmarkTicker));
            return (
              <div
                key={key}
                className="rounded border border-line bg-surface px-2.5 py-2"
                title={metricDefinition(report, key)}
                aria-label={value == null ? notRecordedLabel(label) : undefined}
              >
                <div className="text-[10px] text-ink-muted">{label}</div>
                <div
                  className="mt-0.5 text-[13px] font-semibold tabular-nums text-ink"
                  title={value == null ? NOT_RECORDED_HOVER : undefined}
                >
                  {formatMetricValue(key, value)}
                </div>
                {WIN_RATE_BASIS[key] ? <div className="text-[10px] text-ink-muted">{WIN_RATE_BASIS[key]}</div> : null}
              </div>
            );
          })}

        </div>
      )}
    </section>
  );
}
