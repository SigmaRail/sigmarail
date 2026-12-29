/**
 * The market measures Studio follows, read from stored figures only (issue 1654).
 *
 * A measure is one stored column and the line it is read against: another stored column (a
 * moving average) or a fixed level (50% of stocks). Nothing here evaluates a strategy's rule; a
 * crossing is a comparison of two stored figures on two sessions, and a missing figure reads
 * unknown (principles 3 and 4).
 */

/** One session's stored figures, by column name; a missing figure is null. */
export type MarketDay = { date: string; values: Record<string, number | null> };

export type MeasureLine =
  | { kind: "level"; level: number; label: string }
  | { kind: "column"; column: string; label: string };

export type MeasureUnit = "price" | "share" | "index";

export type Measure = {
  id: string;
  name: string;
  /** The column of a `MarketDay` this measure reads. */
  column: string;
  unit: MeasureUnit;
  line: MeasureLine;
  /** The stored fields, as `table.column`, whose use by a strategy's rule marks this measure. */
  fields: string[];
};

const share = (id: string, name: string, column: string, fields: string[]): Measure => ({
  id,
  name,
  column,
  unit: "share",
  line: { kind: "level", level: 0.5, label: "50%" },
  fields,
});

const context = (...columns: string[]) => columns.map((column) => `market_context_daily.${column}`);
const breadth = (...columns: string[]) => columns.map((column) => `broad_market_breadth.${column}`);

export const MEASURES: Measure[] = [
  {
    id: "spy-50d",
    name: "SPY against its 50-day average",
    column: "spy_close",
    unit: "price",
    line: { kind: "column", column: "spy_sma50d", label: "its 50-day average" },
    fields: context("spy_sma50d", "spy_above50d"),
  },
  {
    id: "spy-200d",
    name: "SPY against its 200-day average",
    column: "spy_close",
    unit: "price",
    line: { kind: "column", column: "spy_sma200d", label: "its 200-day average" },
    fields: context("spy_sma200d", "spy_above200d"),
  },
  share("sp500-20d", "S&P 500 stocks above their 20-day average", "sp500_pct_above_sma20d", breadth("pct_above_sma20d")),
  share("sp500-50d", "S&P 500 stocks above their 50-day average", "sp500_pct_above_sma50d", breadth("pct_above_sma50d")),
  share("sp500-200d", "S&P 500 stocks above their 200-day average", "sp500_pct_above_sma200d", breadth("pct_above_sma200d")),
  share("broad-20d", "All stocks above their 20-day average", "pct_above_sma20d", [
    ...context("pct_above_sma20d"),
    ...breadth("pct_above_sma20d"),
  ]),
  share("broad-50d", "All stocks above their 50-day average", "pct_above_sma50d", [
    ...context("pct_above_sma50d", "breadth_50d"),
    ...breadth("pct_above_sma50d"),
  ]),
  share("broad-200d", "All stocks above their 200-day average", "pct_above_sma200d", [
    ...context("pct_above_sma200d", "breadth_200d"),
    ...breadth("pct_above_sma200d"),
  ]),
  {
    id: "vix-20d",
    name: "VIX against its 20-day average",
    column: "vix_close",
    unit: "index",
    line: { kind: "column", column: "vix_sma20d", label: "its 20-day average" },
    fields: context("vix_close", "vix_sma20d", "vix_vs_sma20d_pct"),
  },
];

export const measureById = (id: string | null | undefined): Measure | null => MEASURES.find((m) => m.id === id) ?? null;

export type Side = "above" | "below" | "on" | "unknown";
/** The line crossed since the session before: "none" is a known stay, "unknown" a missing figure. */
export type Crossing = "above" | "below" | "none" | "unknown";

export type MeasureReading = {
  /** The stored session read: the latest on or before the chosen date; null when there is none. */
  date: string | null;
  value: number | null;
  line: number | null;
  side: Side;
  crossing: Crossing;
  /** The measure's values over the sessions up to the one read, oldest first, for the small line. */
  spark: Array<number | null>;
};

const known = (value: number | null | undefined): value is number => typeof value === "number" && Number.isFinite(value);

export function lineValue(measure: Measure, day: MarketDay | undefined): number | null {
  if (!day) return null;
  if (measure.line.kind === "level") return measure.line.level;
  const value = day.values[measure.line.column];
  return known(value) ? value : null;
}

function sideOf(value: number | null, line: number | null): Side {
  if (!known(value) || !known(line)) return "unknown";
  return value > line ? "above" : value < line ? "below" : "on";
}

/** The index of the latest day on or before `asOf`; -1 when every day is later. `days` is oldest first. */
export function sessionIndex(days: MarketDay[], asOf: string): number {
  for (let i = days.length - 1; i >= 0; i -= 1) if (days[i].date <= asOf) return i;
  return -1;
}

export const SPARK_SESSIONS = 30;

export function measureReading(measure: Measure, days: MarketDay[], asOf: string): MeasureReading {
  const at = sessionIndex(days, asOf);
  if (at < 0) return { date: null, value: null, line: null, side: "unknown", crossing: "unknown", spark: [] };
  const valueOf = (day: MarketDay | undefined) => {
    const value = day?.values[measure.column];
    return known(value) ? value : null;
  };
  const value = valueOf(days[at]);
  const line = lineValue(measure, days[at]);
  const side = sideOf(value, line);
  const before = at > 0 ? sideOf(valueOf(days[at - 1]), lineValue(measure, days[at - 1])) : "unknown";
  let crossing: Crossing = "unknown";
  if (side !== "unknown" && before !== "unknown") {
    if (side === "above" && before !== "above") crossing = "above";
    else if (side === "below" && before !== "below") crossing = "below";
    else crossing = "none";
  }
  const spark = days.slice(Math.max(0, at - SPARK_SESSIONS + 1), at + 1).map(valueOf);
  return { date: days[at].date, value, line, side, crossing, spark };
}

export type SessionReturn = { from: string | null; to: string | null; value: number | null };

/**
 * The change in one stored column from the first session on or after `start` to the latest on or
 * before `end`, as a fraction. Unknown when either figure is missing.
 */
export function sessionReturn(days: MarketDay[], column: string, start: string, end: string): SessionReturn {
  const first = days.find((day) => day.date >= start);
  const last = days[sessionIndex(days, end)];
  if (!first || !last || first.date > last.date) return { from: null, to: null, value: null };
  const a = first.values[column];
  const b = last.values[column];
  return { from: first.date, to: last.date, value: known(a) && known(b) && a !== 0 ? b / a - 1 : null };
}

/** One industry's stored strength figures on one session. */
export type GroupStrengthRow = { group_name: string; member_count: number | null; group_rank: number | null };

export type IndustryMove = { name: string; members: number; before: number; now: number; change: number };

/** Industries with fewer stocks than this on either session are left out. */
export const MIN_INDUSTRY_MEMBERS = 5;

/**
 * The industries whose strength percentile rose and fell most between two sessions. The stored
 * percentile runs from 0 (the weakest group) to 100 (the strongest), so a rise is a gain in
 * strength. A group with fewer than five stocks on either session, or with a figure missing on
 * either, is left out; an unchanged group is in neither list.
 */
export function industryMoves(now: GroupStrengthRow[], before: GroupStrengthRow[], limit = 8): { rose: IndustryMove[]; fell: IndustryMove[] } {
  const earlier = new Map(before.map((row) => [row.group_name, row]));
  const moves: IndustryMove[] = [];
  for (const row of now) {
    const prior = earlier.get(row.group_name);
    if (!prior || !known(row.group_rank) || !known(prior.group_rank)) continue;
    if (!known(row.member_count) || !known(prior.member_count)) continue;
    if (row.member_count < MIN_INDUSTRY_MEMBERS || prior.member_count < MIN_INDUSTRY_MEMBERS) continue;
    moves.push({ name: row.group_name, members: row.member_count, before: prior.group_rank, now: row.group_rank, change: row.group_rank - prior.group_rank });
  }
  const byName = (a: IndustryMove, b: IndustryMove) => a.name.localeCompare(b.name);
  return {
    rose: moves.filter((m) => m.change > 0).sort((a, b) => b.change - a.change || byName(a, b)).slice(0, limit),
    fell: moves.filter((m) => m.change < 0).sort((a, b) => a.change - b.change || byName(a, b)).slice(0, limit),
  };
}

const MARKET_FIELD = /sigmarail\.field\.(market_context_daily|broad_market_breadth)\.([a-z0-9_]+)\./g;

/**
 * The measures whose stored fields a strategy document names, and how many other stored market
 * fields it names that no measure here covers. This reads the document's text for field names;
 * it does not evaluate any rule. The date field is every query's key, not a figure, and is not counted.
 */
export function measuresRead(spec: unknown): { measures: Set<string>; others: number } {
  const text = JSON.stringify(spec ?? null) ?? "";
  const named = new Set<string>();
  for (const match of text.matchAll(MARKET_FIELD)) named.add(`${match[1]}.${match[2]}`);
  const measures = new Set<string>();
  let others = 0;
  for (const field of named) {
    if (field.endsWith(".date") || field.endsWith(".universe")) continue;
    const reading = MEASURES.filter((m) => m.fields.includes(field));
    if (reading.length === 0) others += 1;
    reading.forEach((m) => measures.add(m.id));
  }
  return { measures, others };
}

/** Which line a measure crossed since the session before, as a sentence. */
export function crossingWords(measure: Measure, reading: Pick<MeasureReading, "side" | "crossing">): string {
  const line = measure.line.label;
  if (reading.side === "unknown") return "Unknown: a figure is not stored for this session.";
  if (reading.crossing === "above") return `Moved above ${line} since the session before.`;
  if (reading.crossing === "below") return `Moved below ${line} since the session before.`;
  const where = reading.side === "on" ? `On ${line}` : `${reading.side === "above" ? "Above" : "Below"} ${line}`;
  if (reading.crossing === "none") return `${where}, as in the session before.`;
  return `${where}. Whether it crossed is unknown: a figure is not stored for the session before.`;
}
