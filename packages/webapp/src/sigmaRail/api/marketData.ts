/**
 * The stored market figures the Market and Dashboard pages read (issue 1654): the daily market
 * context, the S&P 500's breadth and each industry's strength percentile. Every figure is a stored
 * column; a missing one stays null.
 */

import { getActiveTenantId } from "../lib/tenantRequest";
import type { GroupStrengthRow, MarketDay } from "../market/measures";
import { coreQueryRows } from "./dailyMovingAverages";
import { fetchMarketContext, type MarketContextPoint } from "./screens";

const ROW_LIMIT = 1000;
const SP500_COLUMNS = ["pct_above_sma20d", "pct_above_sma50d", "pct_above_sma200d"] as const;
const GROUP_COLUMNS = ["group_name", "member_count", "group_rank"] as const;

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

/** The periods a group's strength is stored for, as the stored value and the words for it. */
export const STRENGTH_PERIODS = [
  { value: "perf_1m", label: "1 month" },
  { value: "perf_3m", label: "3 months" },
  { value: "perf_6m", label: "6 months" },
  { value: "perf_1y", label: "1 year" },
] as const;
export type StrengthPeriod = (typeof STRENGTH_PERIODS)[number]["value"];

export function industryStrengthQuery(date: string, period: StrengthPeriod) {
  const table = "group_strength_daily";
  return {
    version: 1,
    module_id: "sigmarail.core",
    dataset_id: `sigmarail.core.${table}`,
    select: GROUP_COLUMNS.map((column) => ({ field_id: field(table, column), alias: column })),
    where: {
      op: "all",
      items: [
        { op: "eq", field_id: field(table, "level"), value: "industry" },
        { op: "eq", field_id: field(table, "horizon"), value: period },
        { op: "eq", field_id: field(table, "date"), value: date },
      ],
    },
    order_by: [{ field_id: field(table, "group_name"), direction: "asc" }],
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

/** Every industry's stored strength on one session. */
export async function fetchIndustryStrength(date: string, period: StrengthPeriod): Promise<GroupStrengthRow[]> {
  const rows = await coreQueryRows(tenant(), industryStrengthQuery(date, period));
  return rows.map((row) => ({
    group_name: String(row.group_name ?? ""),
    member_count: numberOrNull(row.member_count),
    group_rank: numberOrNull(row.group_rank),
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
