/**
 * The stored market figures the Market and Dashboard pages read (issue 1654): the daily market
 * context, the breadth of the whole market and of each group, the leading stocks, the McClellan pair,
 * the index funds' prices and the rotation figures. Every figure is a stored column; a missing one
 * stays null.
 */

import { getActiveTenantId } from "../lib/tenantRequest";
import type { MarketDay } from "../market/measures";
import type { RotationItem, RotationLevel } from "../market/rotation";
import type { LeaderState } from "../market/signals";
import { authenticatedFetch } from "./authenticatedFetch";
import { coreQueryRows } from "./dailyMovingAverages";
import { failedResponse, SERVER_UNREADABLE } from "./httpErrors";
import { fetchMarketContext, type MarketContextPoint } from "./screens";

const ROW_LIMIT = 1000;
const SP500_COLUMNS = ["pct_above_sma20d", "pct_above_sma50d", "pct_above_sma200d"] as const;

const field = (table: string, column: string) => `sigmarail.field.${table}.${column}.${column}`;
const numberOrNull = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);

export function sp500BreadthQuery(startDate: string, endDate: string) {
  const table = "broad_market_breadth";
  return {
    version: 1,
    module_id: "sigmarail.core",
    dataset_id: `sigmarail.core.${table}`,
    select: ["date", ...SP500_COLUMNS].map((column) => ({ field_id: field(table, column), alias: column })),
    // The dataset's time field is filtered by name: it has no reviewed as-of reading.
    where: {
      op: "all",
      items: [
        { op: "eq", field_id: field(table, "universe"), value: "sp500" },
        { op: "gte", field_id: field(table, "date"), value: startDate },
        { op: "lte", field_id: field(table, "date"), value: endDate },
      ],
    },
    order_by: [{ field_id: field(table, "date"), direction: "asc" }],
    limit: ROW_LIMIT,
  };
}

function tenant(): string {
  const tenantId = getActiveTenantId();
  if (!tenantId) throw new Error("No active tenant");
  return tenantId;
}

/** The market context's figures by session, oldest first. */
export async function fetchMarketContextDays(startDate: string, endDate: string): Promise<MarketDay[]> {
  const points = await fetchMarketContext(startDate, endDate, ROW_LIMIT);
  return points
    .map((point: MarketContextPoint) => {
      const values: Record<string, number | null> = {};
      for (const [key, value] of Object.entries(point)) if (key !== "date") values[key] = numberOrNull(value);
      return { date: String(point.date).slice(0, 10), values };
    })
    .sort((a, b) => a.date.localeCompare(b.date));
}

/** The S&P 500's breadth by session, oldest first, each column named `sp500_<column>`. */
export async function fetchSp500BreadthDays(startDate: string, endDate: string): Promise<MarketDay[]> {
  const rows = await coreQueryRows(tenant(), sp500BreadthQuery(startDate, endDate));
  return rows.map((row) => ({
    date: String(row.date).slice(0, 10),
    values: Object.fromEntries(SP500_COLUMNS.map((column) => [`sp500_${column}`, numberOrNull(row[column])])),
  }));
}

/** Two lists of days joined by date, oldest first; a session only one list has keeps its own figures. */
export function mergeDays(...lists: MarketDay[][]): MarketDay[] {
  const byDate = new Map<string, MarketDay>();
  for (const list of lists) {
    for (const day of list) {
      const held = byDate.get(day.date);
      byDate.set(day.date, held ? { date: day.date, values: { ...held.values, ...day.values } } : day);
    }
  }
  return [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date));
}

type Filter = { op: "eq" | "gte" | "lte"; field_id: string; value: string | number } | { op: "any"; items: Filter[] };

/** One stored table's columns, filtered and ordered by column name. */
function tableQuery(table: string, columns: readonly string[], where: (column: (name: string) => string) => Filter[], orderBy: string) {
  const id = (name: string) => field(table, name);
  return {
    version: 1,
    module_id: "sigmarail.core",
    dataset_id: `sigmarail.core.${table}`,
    select: columns.map((column) => ({ field_id: id(column), alias: column })),
    where: { op: "all", items: where(id) },
    order_by: [{ field_id: id(orderBy), direction: "asc" }],
    limit: ROW_LIMIT,
  };
}

const between = (id: (name: string) => string, startDate: string, endDate: string): Filter[] => [
  { op: "gte", field_id: id("date"), value: startDate },
  { op: "lte", field_id: id("date"), value: endDate },
];
const oneOf = (fieldId: string, values: readonly string[]): Filter => ({ op: "any", items: values.map((value) => ({ op: "eq", field_id: fieldId, value })) });
const dateOf = (row: Record<string, unknown>) => String(row.date).slice(0, 10);
const byDate = <T extends { date: string }>(rows: T[]): T[] => rows.sort((a, b) => a.date.localeCompare(b.date));

/** The name the whole broad market is stored under, as its own group. */
export const WHOLE_MARKET = "Broad market";
export type GroupLevel = "market" | "sector" | "size";
export type Average = "ema21d" | "sma50d" | "sma200d";

/** One group on one session. Shares are fractions of its stocks. */
export type GroupDay = {
  level: string;
  name: string;
  date: string;
  members: number | null;
  above: Record<Average, number | null>;
  newHighs: number | null;
  newLows: number | null;
};

const GROUP_DAY_COLUMNS = ["level", "group_name", "date", "member_count", "pct_above_ema21d", "pct_above_sma50d", "pct_above_sma200d", "new_highs_52w", "new_lows_52w"] as const;

export const groupSeriesQuery = (level: GroupLevel, name: string, startDate: string, endDate: string) =>
  tableQuery(
    "market_group_daily",
    GROUP_DAY_COLUMNS,
    (id) => [{ op: "eq", field_id: id("level"), value: level }, { op: "eq", field_id: id("group_name"), value: name }, ...between(id, startDate, endDate)],
    "date",
  );

/** Every sector and company size on a few sessions. */
export const groupsOnQuery = (dates: readonly string[]) =>
  tableQuery("market_group_daily", GROUP_DAY_COLUMNS, (id) => [oneOf(id("level"), ["sector", "size"]), oneOf(id("date"), dates)], "date");

const groupDay = (row: Record<string, unknown>): GroupDay => ({
  level: String(row.level ?? ""),
  name: String(row.group_name ?? ""),
  date: dateOf(row),
  members: numberOrNull(row.member_count),
  above: { ema21d: numberOrNull(row.pct_above_ema21d), sma50d: numberOrNull(row.pct_above_sma50d), sma200d: numberOrNull(row.pct_above_sma200d) },
  newHighs: numberOrNull(row.new_highs_52w),
  newLows: numberOrNull(row.new_lows_52w),
});

export async function fetchGroupSeries(level: GroupLevel, name: string, startDate: string, endDate: string): Promise<GroupDay[]> {
  return byDate((await coreQueryRows(tenant(), groupSeriesQuery(level, name, startDate, endDate))).map(groupDay));
}

export async function fetchGroupsOn(dates: readonly string[]): Promise<GroupDay[]> {
  return byDate((await coreQueryRows(tenant(), groupsOnQuery(dates))).map(groupDay));
}

/** The leading stocks' counts on one session. */
export type LeaderDay = {
  date: string;
  leaders: number | null;
  below_sma50d: number | null;
  near_ema21d: number | null;
  trending: number | null;
  extended: number | null;
  /** Of the leaders 20 sessions earlier, the fraction above their 50-day average now. */
  held: number | null;
  /** How many led 20 sessions earlier. */
  leadersBefore: number | null;
};

const LEADER_COLUMNS = ["date", "leaders", "below_sma50d", "near_ema21d", "trending", "extended", "leaders_20d_ago", "held_sma50d"] as const;
export const leaderDaysQuery = (startDate: string, endDate: string) =>
  tableQuery("market_leaders_daily", LEADER_COLUMNS, (id) => between(id, startDate, endDate), "date");

export async function fetchLeaderDays(startDate: string, endDate: string): Promise<LeaderDay[]> {
  const rows = await coreQueryRows(tenant(), leaderDaysQuery(startDate, endDate));
  return byDate(
    rows.map((row) => {
      const earlier = numberOrNull(row.leaders_20d_ago);
      const held = numberOrNull(row.held_sma50d);
      return {
        date: dateOf(row),
        leaders: numberOrNull(row.leaders),
        below_sma50d: numberOrNull(row.below_sma50d),
        near_ema21d: numberOrNull(row.near_ema21d),
        trending: numberOrNull(row.trending),
        extended: numberOrNull(row.extended),
        held: earlier && held !== null ? held / earlier : null,
        leadersBefore: earlier,
      };
    }),
  );
}

/** What makes a stock a leader (the stored counts' own rule). */
const LEADER_RATING = 90;
const LEADER_DOLLAR_VOLUME = 100_000_000;

export const leaderStocksQuery = (date: string) =>
  tableQuery(
    "market_stock_daily",
    ["ticker", "above_sma50d", "ext21d_atr"],
    (id) => [
      { op: "eq", field_id: id("date"), value: date },
      { op: "gte", field_id: id("rs_rating"), value: LEADER_RATING },
      { op: "gte", field_id: id("adv20_dollar"), value: LEADER_DOLLAR_VOLUME },
    ],
    "ticker",
  );

/** The leaders on one session, by ticker: the table stores a stock's current ticker on every date, so two sessions compare. One whose place against its averages is unknown isn't counted, as in the stored counts. */
export async function fetchLeaderStocks(date: string): Promise<string[]> {
  const rows = await coreQueryRows(tenant(), leaderStocksQuery(date));
  return rows
    .filter((row) => row.above_sma50d != null && (!row.above_sma50d || numberOrNull(row.ext21d_atr) !== null))
    .map((row) => String(row.ticker));
}

export type McclellanUniverse = "sp500" | "broad_market";
export type McclellanDay = { date: string; mco: number | null; mcsi: number | null; mcsi_sma10: number | null };

export const mcclellanQuery = (universe: McclellanUniverse, startDate: string, endDate: string) =>
  tableQuery(
    "breadth_mcclellan_daily",
    ["date", "mco", "mcsi", "mcsi_sma10"],
    (id) => [{ op: "eq", field_id: id("universe"), value: universe }, ...between(id, startDate, endDate)],
    "date",
  );

export async function fetchMcclellanDays(universe: McclellanUniverse, startDate: string, endDate: string): Promise<McclellanDay[]> {
  const rows = await coreQueryRows(tenant(), mcclellanQuery(universe, startDate, endDate));
  return byDate(rows.map((row) => ({ date: dateOf(row), mco: numberOrNull(row.mco), mcsi: numberOrNull(row.mcsi), mcsi_sma10: numberOrNull(row.mcsi_sma10) })));
}

/** The index funds the page reads, in the order it lists them, and the index each follows. */
export const INDEX_FUNDS = [
  { ticker: "SPY", name: "S&P 500" },
  { ticker: "RSP", name: "S&P 500, equal weight" },
  { ticker: "QQQ", name: "Nasdaq-100" },
  { ticker: "QQQE", name: "Nasdaq-100, equal weight" },
  { ticker: "IWM", name: "Russell 2000" },
] as const;
export type IndexDay = { ticker: string; date: string; close: number | null } & Record<Average, number | null>;

export const indexDaysQuery = (startDate: string, endDate: string) =>
  tableQuery(
    "screener_split_prices_daily",
    ["ticker", "date", "close", "ema21d", "sma50d", "sma200d"],
    (id) => [oneOf(id("ticker"), INDEX_FUNDS.map((fund) => fund.ticker)), ...between(id, startDate, endDate)],
    "date",
  );

export async function fetchIndexDays(startDate: string, endDate: string): Promise<IndexDay[]> {
  const rows = await coreQueryRows(tenant(), indexDaysQuery(startDate, endDate));
  return byDate(
    rows.map((row) => ({
      ticker: String(row.ticker),
      date: dateOf(row),
      close: numberOrNull(row.close),
      ema21d: numberOrNull(row.ema21d),
      sma50d: numberOrNull(row.sma50d),
      sma200d: numberOrNull(row.sma200d),
    })),
  );
}

/** A stock's own figures on the last session, beside its path. */
export type StockFigures = {
  /** 0 to 100. */
  rating: number | null;
  /** The close less the 21-day average, in 14-day average true ranges. */
  rangesFromEma21d: number | null;
  /** The session's return, a fraction. */
  dayReturn: number | null;
  /** Null for a stock that isn't a leader, or whose place is unknown. */
  leaderState: LeaderState | null;
};
export type RotationRow = RotationItem & { members: number | null; stock: StockFigures | null };
export type Rotation = { sessions: string[]; rows: RotationRow[] };

const ROTATION_QUERY = `query MarketRotation($asOfDate: String!, $level: String!, $weeks: Int, $tenantId: ID!) {
  sigmarailMarketRotation(asOfDate: $asOfDate, level: $level, weeks: $weeks, tenantId: $tenantId)
}`;
/** Weekly points read: 26 weeks to step through, and the one before them to compare the first with. */
export const ROTATION_WEEKS = 27;
const LEADER_STATES: readonly string[] = ["below_sma50d", "near_ema21d", "trending", "extended"] satisfies LeaderState[];

/** The path of every sector, industry or stock over the last weeks, oldest week first. */
export async function fetchRotation(asOfDate: string, level: RotationLevel): Promise<Rotation> {
  const response = await authenticatedFetch("/api/graphql/", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({ query: ROTATION_QUERY, variables: { asOfDate, level, weeks: ROTATION_WEEKS, tenantId: tenant() } }),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) throw failedResponse(response, payload);
  if (payload?.errors?.length) throw new Error(payload.errors.map((error: { message?: string }) => error.message ?? "").filter(Boolean).join(" "));
  const answer = payload?.data?.sigmarailMarketRotation;
  if (answer?.error) throw new Error(String(answer.error));
  if (!Array.isArray(answer?.sessions) || !Array.isArray(answer?.rows)) throw new Error(SERVER_UNREADABLE);
  const text = (value: unknown) => (typeof value === "string" && value ? value : null);
  const figures = (values: unknown) => answer.sessions.map((_: string, week: number) => numberOrNull(Array.isArray(values) ? values[week] : null));
  return {
    sessions: answer.sessions.map((date: unknown) => String(date).slice(0, 10)),
    rows: answer.rows.map((row: Record<string, unknown>) => {
      const name = text(row.name) ?? String(row.id);
      const ticker = text(row.ticker);
      return {
        key: String(row.id),
        label: ticker ?? name,
        ticker,
        name,
        sector: text(row.sector),
        industry: text(row.industry),
        strength: figures(row.strength),
        change: figures(row.change),
        members: numberOrNull(row.member_count),
        stock:
          level === "stock"
            ? {
                rating: numberOrNull(row.rs_rating),
                rangesFromEma21d: numberOrNull(row.ext21d_atr),
                dayReturn: numberOrNull(row.total_return),
                leaderState: LEADER_STATES.includes(String(row.leader_state)) ? (row.leader_state as LeaderState) : null,
              }
            : null,
      };
    }),
  };
}
