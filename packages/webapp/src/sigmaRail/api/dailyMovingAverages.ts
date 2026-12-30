/**
 * A ticker's stored daily moving averages, from the backend's GraphQL core query (issue #1088,
 * ADR 0029).
 *
 * These are the stored columns of `screener_price_tech_daily` (`sma10d`, `ema21d`, `sma50d`,
 * `sma200d`), the same values the ticker's chart page draws; nothing is computed here.
 */

import { addCalendarDays } from "../lib/probeWindow";
import { getActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse } from "./httpErrors";

export const CORE_QUERY = `query SigmaRailCoreQuery($tenantId: ID!, $query: GenericScalar!) {
  sigmarailCoreQuery(query: $query, tenantId: $tenantId)
}`;

const DATASET_ID = "sigmarail.core.screener_price_tech_daily";
const COLUMNS = ["date", "sma10d", "ema21d", "sma50d", "sma200d"] as const;
/** The data query returns at most 1000 rows; 1300 calendar days stay well under that in sessions. */
const SPAN_DAYS = 1300;
const ROW_LIMIT = 1000;

export type DailyMovingAverageRow = {
  date: string;
  sma10d: number | null;
  ema21d: number | null;
  sma50d: number | null;
  sma200d: number | null;
};

function fieldId(column: string): string {
  return `sigmarail.field.screener_price_tech_daily.${column}.${column}`;
}

/** The date range cut into spans the data query can return whole, oldest first. */
export function dateSpans(startDate: string, endDate: string, spanDays = SPAN_DAYS): Array<[string, string]> {
  const spans: Array<[string, string]> = [];
  let from = startDate;
  while (from <= endDate) {
    const last = addCalendarDays(from, spanDays - 1);
    const to = last < endDate ? last : endDate;
    spans.push([from, to]);
    from = addCalendarDays(to, 1);
  }
  return spans;
}

export function dailyMovingAveragesQuery(ticker: string, startDate: string, endDate: string) {
  return {
    version: 1,
    module_id: "sigmarail.core",
    dataset_id: DATASET_ID,
    select: COLUMNS.map((column) => ({ field_id: fieldId(column), alias: column })),
    where: { op: "eq", field_id: fieldId("ticker"), value: ticker },
    start_date: startDate,
    end_date: endDate,
    order_by: [{ field_id: fieldId("date"), direction: "asc" }],
    limit: ROW_LIMIT,
  };
}

function numberOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

type CoreQueryResult = { rows?: Array<Record<string, unknown>>; error?: string; code?: string };
type GraphQLResponse = { data?: { sigmarailCoreQuery?: CoreQueryResult | null } | null; errors?: Array<{ message?: string }> };

/** One span's rows; a refused or failed query throws, so it never reads as "no stored averages". */
export async function coreQueryRows(tenantId: string, query: Record<string, unknown>): Promise<Array<Record<string, unknown>>> {
  const response = await authenticatedFetch("/api/graphql/", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({ query: CORE_QUERY, variables: { tenantId, query } }),
  });
  const payload = (await response.json().catch(() => null)) as GraphQLResponse | null;
  if (!response.ok) throw failedResponse(response, payload);
  if (payload?.errors?.length) {
    throw new Error(payload.errors.map((error) => error.message || "GraphQL request failed").join("; "));
  }
  const result = payload?.data?.sigmarailCoreQuery;
  // The field reports its own failures inside the result: {error, code}.
  if (result?.code || result?.error) throw new Error(result.error || `Core query failed (${result.code})`);
  if (!Array.isArray(result?.rows)) throw new Error("The core query returned no rows list");
  return result.rows;
}

/** The stored daily averages for ``ticker`` from ``startDate`` through ``endDate``, by date. */
export async function fetchDailyMovingAverages(
  ticker: string,
  startDate: string,
  endDate: string,
): Promise<DailyMovingAverageRow[]> {
  const tenantId = getActiveTenantId();
  if (!tenantId) throw new Error("No active tenant");
  const symbol = ticker.trim().toUpperCase();
  const pages = await Promise.all(
    dateSpans(startDate, endDate).map(([from, to]) => coreQueryRows(tenantId, dailyMovingAveragesQuery(symbol, from, to))),
  );
  return pages.flat().map((row) => ({
    date: String(row.date ?? "").slice(0, 10),
    sma10d: numberOrNull(row.sma10d),
    ema21d: numberOrNull(row.ema21d),
    sma50d: numberOrNull(row.sma50d),
    sma200d: numberOrNull(row.sma200d),
  }));
}
