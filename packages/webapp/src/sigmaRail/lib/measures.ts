import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchGlossary } from "../api/glossary";
import type { SpecGlossaryEntry } from "../learn/specContent";
import { formatMoney, formatNumber, formatPercent, formatPoints, type Sign } from "./format";

/**
 * One row per measure (#1003): its name and how its value is written, the same on every page.
 *
 * A measure with a glossary entry is named by the entry's served term (ADR 0083; Architect on
 * #1003), so Studio and the SigmaRail MCP call it the same thing: its row holds the glossary id
 * and no label. A measure with no entry yet keeps Studio's own label until the Spec adds one.
 * Definitions are the report's or the glossary's, never this table's. Units and formats are
 * Studio's, by the Product designer's rules on #1003.
 */
export type MeasureRule = {
  /** The glossary entry that names it; then the row has no label of its own. */
  glossary?: string;
  /** Studio's label, only while the glossary has no entry for it. */
  label?: string;
  /** A short form for a narrow column; the long label is its hover text. */
  short?: string;
  kind: "percent" | "points" | "number" | "money";
  digits: number;
  sign: Sign;
};

const percent = (digits: number, sign: Sign) => ({ kind: "percent", digits, sign }) as const;
const ratio = { kind: "number", digits: 2, sign: "auto" } as const;

export const MEASURES = {
  // Returns and other changes: signed, 1 decimal.
  total_return: { glossary: "total_return", ...percent(1, "always") },
  annual_return: { label: "Annual return", ...percent(1, "always") },
  benchmark_return: { label: "Benchmark return", ...percent(1, "always") },
  spy_return: { label: "SPY return", ...percent(1, "always") },
  relative_return: { label: "Return vs benchmark", kind: "points", digits: 1, sign: "always" },
  // Worst drawdown is a size: no sign, 1 decimal, whichever sign is stored.
  max_drawdown: { glossary: "max_drawdown", short: "Max DD", ...percent(1, "none") },
  // Win rates: whole percent, no sign (the designer's rule on #1003), for LEAN's rate and SigmaRail's own count alike.
  win_rate: { glossary: "win_rate", ...percent(0, "none") },
  closed_record_win_rate: { glossary: "win_rate", ...percent(0, "none") },
  // Ratios: 2 decimals.
  sharpe_ratio: { label: "Sharpe", ...ratio },
  sortino_ratio: { label: "Sortino", ...ratio },
  profit_factor: { label: "Profit factor", ...ratio },
  average_win_loss_ratio: { label: "Average win ÷ average loss", ...ratio },
  alpha: { label: "Alpha", ...ratio },
  beta: { label: "Beta", ...ratio },
  information_ratio: { label: "Information ratio", ...ratio },
  // Counts: whole, thousands separators.
  total_orders: { label: "Orders", kind: "number", digits: 0, sign: "auto" },
  // Account money: no cents. Prices, fees and costs: cents.
  start_equity: { label: "Start equity", kind: "money", digits: 0, sign: "auto" },
  end_equity: { label: "End equity", kind: "money", digits: 0, sign: "auto" },
  total_fees: { label: "Fees", kind: "money", digits: 2, sign: "auto" },
  entry_price: { label: "Entry price", kind: "money", digits: 2, sign: "auto" },
  exit_price: { label: "Exit price", kind: "money", digits: 2, sign: "auto" },
  mark_price: { label: "Mark price", kind: "money", digits: 2, sign: "auto" },
  // A trade's largest moves are sizes.
  mae_pct: { label: "Largest move against", short: "MAE", ...percent(1, "none") },
  mfe_pct: { label: "Largest move in favour", short: "MFE", ...percent(1, "none") },
} satisfies Record<string, MeasureRule>;

export type MeasureKey = keyof typeof MEASURES;

/**
 * The hover text on a measure shown as the missing mark: a row or card is a cell, so it shows
 * "—"; a sentence says "not recorded" instead (designer on #1003).
 */
export const NOT_RECORDED_HOVER = "Not recorded for this run";

/** The hover on an open lot's last close: the close in the run's final session record. */
export const LAST_CLOSE_HOVER = "The last close the run recorded for this symbol.";

/** What a screen reader says for a measure shown as the missing mark: a sentence, not "dash" (#1003). */
export function notRecordedLabel(label: string): string {
  return `${label}: not recorded for this run`;
}

/** Glossary terms by entry id. */
export type GlossaryTerms = Record<string, string>;

export function glossaryTerms(entries: ReadonlyArray<Pick<SpecGlossaryEntry, "id" | "term">>): GlossaryTerms {
  return Object.fromEntries(entries.map((entry) => [entry.id, entry.term]));
}

function rule(key: string): MeasureRule | undefined {
  return (MEASURES as Record<string, MeasureRule>)[key];
}

/** Words for an id, first letter capitalised: "tracking_error" → "Tracking error". */
function words(id: string): string {
  const text = id.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/**
 * A measure's long name: the served glossary term when it has an entry, else Studio's label.
 * With no glossary loaded (it failed) the entry's id reads as words; an unknown key does too.
 */
export function measureTitle(key: string, terms: GlossaryTerms): string {
  const r = rule(key);
  if (r?.glossary) return terms[r.glossary] ?? words(r.glossary);
  return r?.label ?? words(key);
}

/**
 * A measure's name on the page. `short` gives the narrow-column form where there is one (its
 * hover text is `measureTitle`); the benchmark's return names its ticker when known.
 */
export function measureLabel(
  key: string,
  terms: GlossaryTerms,
  { short = false, benchmarkTicker }: { short?: boolean; benchmarkTicker?: string | null } = {},
): string {
  if (short && rule(key)?.short) return rule(key)!.short!;
  const title = measureTitle(key, terms);
  return key === "benchmark_return" && benchmarkTicker ? `${title} (${benchmarkTicker})` : title;
}

/** A measure's value by its rule; an unknown key is a number with 2 decimals. */
export function formatMeasure(key: MeasureKey | string, value: number | null | undefined): string {
  const r = rule(key) ?? ratio;
  const options = { digits: r.digits, sign: r.sign };
  switch (r.kind) {
    case "percent":
      return formatPercent(value, options);
    case "points":
      return formatPoints(value, options);
    case "money":
      return formatMoney(value, options);
    default:
      return formatNumber(value, options);
  }
}

/**
 * The served glossary's terms, or null until it has answered, so a label never arrives after
 * its number. The app shell loads the glossary once (the same query as the Learn sidecar's);
 * when it fails this gives no terms, and names fall back to words.
 */
export function useMeasureTerms(): GlossaryTerms | null {
  const query = useQuery({ queryKey: ["sigmarail-glossary"], queryFn: fetchGlossary, staleTime: Infinity });
  return useMemo(() => (query.data ? glossaryTerms(query.data) : query.isError ? {} : null), [query.data, query.isError]);
}

/** Worst and best while open, as the engine measures them (LEAN TradeBuilder; Architect, #1003). */
export const WORST_WHILE_OPEN = "The trade's lowest value below its cost since the position opened, measured at the price the engine sees each step: on daily data, at each day's close.";
export const BEST_WHILE_OPEN = "The trade's highest value above its cost since the position opened, measured at the price the engine sees each step: on daily data, at each day's close.";
