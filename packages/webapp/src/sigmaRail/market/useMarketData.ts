/**
 * The data hooks behind the Market and Dashboard pages (issue 1654), kept apart from their
 * layouts so another surface can read the same figures.
 */

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchIndustryStrength, fetchMarketContextDays, fetchSp500BreadthDays, mergeDays, type StrengthPeriod } from "../api/marketData";
import { addCalendarDays } from "../lib/probeWindow";
import { industryMoves, sessionIndex, type MarketDay } from "./measures";

/** Calendar days read before the chosen session: about 250 sessions, under the query's 1000 rows. */
export const MARKET_WINDOW_DAYS = 365;
const FIVE_MINUTES = 5 * 60_000;

/** The stored market figures by session up to `asOf`, oldest first. */
export function useMarketDays(asOf: string, startDate?: string | null) {
  const windowStart = asOf ? addCalendarDays(asOf, -MARKET_WINDOW_DAYS) : "";
  // A deployment that started before the window widens it, so SPY's return covers the same dates.
  const start = startDate && startDate < windowStart ? startDate : windowStart;
  const context = useQuery({
    queryKey: ["market-days", "context", start, asOf],
    queryFn: () => fetchMarketContextDays(start, asOf),
    enabled: Boolean(asOf),
    staleTime: FIVE_MINUTES,
  });
  const sp500 = useQuery({
    queryKey: ["market-days", "sp500", windowStart, asOf],
    queryFn: () => fetchSp500BreadthDays(windowStart, asOf),
    enabled: Boolean(asOf),
    staleTime: FIVE_MINUTES,
  });
  const days = useMemo<MarketDay[]>(() => mergeDays(context.data ?? [], sp500.data ?? []), [context.data, sp500.data]);
  return { context, sp500, days };
}

/** How many sessions back the industries are compared with: one week of sessions. */
export const WEEK_SESSIONS = 5;

/** The industries whose strength percentile moved most between `asOf`'s session and the one a week of sessions earlier. */
export function useIndustryMoves(days: MarketDay[], asOf: string, period: StrengthPeriod) {
  const at = sessionIndex(days, asOf);
  const nowDate = at >= 0 ? days[at].date : null;
  const beforeDate = at >= WEEK_SESSIONS ? days[at - WEEK_SESSIONS].date : null;
  const query = useQuery({
    queryKey: ["industry-strength-moves", nowDate, beforeDate, period],
    queryFn: async () => {
      const [now, before] = await Promise.all([fetchIndustryStrength(nowDate!, period), fetchIndustryStrength(beforeDate!, period)]);
      return { stored: now.length, ...industryMoves(now, before) };
    },
    enabled: Boolean(nowDate && beforeDate),
    staleTime: FIVE_MINUTES,
  });
  return { query, nowDate, beforeDate };
}
