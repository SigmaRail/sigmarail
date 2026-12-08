/**
 * The Metrics grid's words and units (#577): each metric under a plain name, dollars with $,
 * rates and returns in percent, and never a field name. Definitions are the report's own
 * (`rate_definitions`), else RunVerdict's local ones.
 */

const LABELS: Record<string, string> = {
  total_return: "Total return",
  annual_return: "Annual return",
  sharpe_ratio: "Sharpe",
  sortino_ratio: "Sortino",
  max_drawdown: "Max drawdown",
  win_rate: "Win rate",
  closed_record_win_rate: "Win rate",
  profit_factor: "Profit factor",
  average_win_loss_ratio: "Average win ÷ average loss",
  total_orders: "Orders",
  total_fees: "Fees",
  start_equity: "Start equity",
  end_equity: "End equity",
  benchmark_return: "Benchmark return",
  relative_return: "Return vs benchmark",
  spy_return: "SPY return",
  alpha: "Alpha",
  beta: "Beta",
  information_ratio: "Information ratio",
};

/** A metric's plain name; the benchmark's return names its ticker when known. */
export function metricLabel(key: string, benchmarkTicker?: string | null): string {
  if (key === "benchmark_return" && benchmarkTicker) return `Benchmark return (${benchmarkTicker})`;
  // An unknown key still reads as words, with its first letter capitalised.
  const words = LABELS[key] ?? key.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

const PERCENT_POINT_KEYS = new Set(["relative_return"]);

/** A metric's value with its unit: $ for dollars, % for rates and returns, points for a difference. */
export function formatMetricValue(key: string, value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  if (PERCENT_POINT_KEYS.has(key)) {
    const pts = value * 100;
    return `${pts >= 0 ? "+" : "−"}${Math.abs(pts).toFixed(2)} pts`;
  }
  if (key.includes("return") || key.includes("drawdown") || key.endsWith("win_rate")) {
    // LEAN records its win rate to the whole percent; more digits would be false precision.
    const digits = key === "win_rate" ? 0 : 2;
    const sign = value < 0 ? "−" : "";
    return `${sign}${Math.abs(value * 100).toFixed(digits)}%`;
  }
  if (key.includes("equity") || key === "total_fees") {
    const sign = value < 0 ? "−" : "";
    return `${sign}$${Math.abs(value).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
  }
  if (key === "total_orders") return String(Math.round(value));
  return value.toFixed(2);
}

/**
 * The metrics the grid shows, in the report's order: those with a value, without the SPY return
 * when it repeats the benchmark return (the report serves both when SPY is the benchmark).
 */
export function shownMetricEntries(metrics: Record<string, number | null | undefined> | null | undefined): [string, number][] {
  const entries = Object.entries(metrics ?? {}).filter(
    (entry): entry is [string, number] => entry[1] != null,
  );
  const hasBenchmark = entries.some(([k]) => k === "benchmark_return");
  return entries.filter(([k]) => !(k === "spy_return" && hasBenchmark));
}
