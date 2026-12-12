import { formatMeasure, measureLabel, type GlossaryTerms } from "../lib/measures";

/**
 * The Metrics grid's words and units (#577): each metric under a plain name, dollars with $,
 * rates and returns in percent, and never a field name. Names and formats are the measures
 * table's (#1003). Definitions are the report's own (`rate_definitions`), else RunVerdict's
 * local ones.
 */

/** A metric's name: the served glossary term, else Studio's label (lib/measures, #1003). */
export function metricLabel(key: string, terms: GlossaryTerms, benchmarkTicker?: string | null): string {
  return measureLabel(key, terms, { benchmarkTicker });
}

/** A metric's value with its unit, by its measure's rule (lib/measures, #1003). */
export function formatMetricValue(key: string, value: number | null | undefined): string {
  return formatMeasure(key, value);
}

/**
 * The metrics the grid shows, in the report's order: every served one, with or without a value, without the SPY return
 * when it repeats the benchmark return (the report serves both when SPY is the benchmark).
 */
export function shownMetricEntries(
  metrics: Record<string, number | null | undefined> | null | undefined,
): [string, number | null][] {
  // A served measure with no value keeps its place (designer on #1003): the grid shows "—".
  const entries = Object.entries(metrics ?? {}).map(([k, v]): [string, number | null] => [k, v ?? null]);
  const hasBenchmark = entries.some(([k]) => k === "benchmark_return");
  return entries.filter(([k]) => !(k === "spy_return" && hasBenchmark));
}
