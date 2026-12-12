/**
 * A ticker's stored daily moving averages, from the backend's typed data query (issue #1088).
 *
 * These are the stored columns of `screener_price_tech_daily` (`sma10d`, `ema21d`, `sma50d`,
 * `sma200d`), the same values the ticker's chart page draws; nothing is computed here.
 */

import { authenticatedFetch } from "./authenticatedFetch";
import { readResponse } from "./httpErrors";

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

function shiftDate(isoDate: string, days: number): string {
  const date = new Date(`${isoDate}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

/** The date range cut into spans the data query can return whole, oldest first. */
export function dateSpans(startDate: string, endDate: string, spanDays = SPAN_DAYS): Array<[string, string]> {
  const spans: Array<[string, string]> = [];
  let from = startDate;
  while (from <= endDate) {
    const last = shiftDate(from, spanDays - 1);
    const to = last < endDate ? last : endDate;
    spans.push([from, to]);
    from = shiftDate(to, 1);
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

/** The stored daily averages for ``ticker`` from ``startDate`` through ``endDate``, by date. */
export async function fetchDailyMovingAverages(
  ticker: string,
  startDate: string,
  endDate: string,
): Promise<DailyMovingAverageRow[]> {
  const symbol = ticker.trim().toUpperCase();
  const pages = await Promise.all(
    dateSpans(startDate, endDate).map(async ([from, to]) => {
      const res = await authenticatedFetch("/api/data/query", {
        method: "POST",
        headers: { Accept: "application/json", "Content-Type": "application/json" },
        body: JSON.stringify(dailyMovingAveragesQuery(symbol, from, to)),
      });
      const payload = (await readResponse(res)) as { rows?: Array<Record<string, unknown>> };
      return payload?.rows ?? [];
    }),
  );
  return pages.flat().map((row) => ({
    date: String(row.date ?? "").slice(0, 10),
    sma10d: numberOrNull(row.sma10d),
    ema21d: numberOrNull(row.ema21d),
    sma50d: numberOrNull(row.sma50d),
    sma200d: numberOrNull(row.sma200d),
  }));
}
