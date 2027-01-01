/**
 * The data hooks behind the Market and Dashboard pages (issue 1654), kept apart from their
 * layouts so another surface can read the same figures.
 */

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  fetchGroupSeries,
  fetchGroupsOn,
  fetchIndexDays,
  fetchLeaderDays,
  fetchLeaderStocks,
  fetchMarketContextDays,
  fetchMcclellanDays,
  fetchRotation,
  fetchSp500BreadthDays,
  mergeDays,
  type GroupLevel,
  type McclellanUniverse,
} from "../api/marketData";
import { addCalendarDays } from "../lib/probeWindow";
import type { MarketDay } from "./measures";
import type { RotationLevel } from "./rotation";

/** Calendar days read before the chosen session: about 250 sessions, under the query's 1000 rows. */
export const MARKET_WINDOW_DAYS = 365;
const FIVE_MINUTES = 5 * 60_000;

/** The stored market figures by session up to `asOf`, oldest first. */
export function useMarketDays(asOf: string) {
  const windowStart = asOf ? addCalendarDays(asOf, -MARKET_WINDOW_DAYS) : "";
  const context = useQuery({
    queryKey: ["market-days", "context", windowStart, asOf],
    queryFn: () => fetchMarketContextDays(windowStart, asOf),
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

/** Calendar days behind the tabs' charts: about 130 sessions, and under 1000 rows for five funds. */
const SERIES_DAYS = 190;

/** One group's breadth by session up to `asOf`, oldest first. */
export function useGroupSeries(asOf: string, level: GroupLevel, name: string) {
  return useQuery({
    queryKey: ["market-tabs", "group", level, name, asOf],
    queryFn: () => fetchGroupSeries(level, name, addCalendarDays(asOf, -SERIES_DAYS), asOf),
    enabled: Boolean(asOf),
    staleTime: FIVE_MINUTES,
  });
}

/** Every sector and company size on the given sessions. */
export function useGroupsOn(dates: string[]) {
  return useQuery({
    queryKey: ["market-tabs", "groups-on", ...dates],
    queryFn: () => fetchGroupsOn(dates),
    enabled: dates.length > 0,
    staleTime: FIVE_MINUTES,
  });
}

export function useLeaderDays(asOf: string) {
  return useQuery({
    queryKey: ["market-tabs", "leaders", asOf],
    queryFn: () => fetchLeaderDays(addCalendarDays(asOf, -SERIES_DAYS), asOf),
    enabled: Boolean(asOf),
    staleTime: FIVE_MINUTES,
  });
}

/** The leaders on one session; waits while the session isn't known. */
export function useLeaderStocks(date: string | null) {
  return useQuery({
    queryKey: ["market-tabs", "leader-stocks", date],
    queryFn: () => fetchLeaderStocks(date!),
    enabled: date !== null,
    staleTime: FIVE_MINUTES,
  });
}

export function useMcclellan(asOf: string, universe: McclellanUniverse) {
  return useQuery({
    queryKey: ["market-tabs", "mcclellan", universe, asOf],
    queryFn: () => fetchMcclellanDays(universe, addCalendarDays(asOf, -SERIES_DAYS), asOf),
    enabled: Boolean(asOf),
    staleTime: FIVE_MINUTES,
  });
}

export function useIndexDays(asOf: string) {
  return useQuery({
    queryKey: ["market-tabs", "indexes", asOf],
    queryFn: () => fetchIndexDays(addCalendarDays(asOf, -SERIES_DAYS), asOf),
    enabled: Boolean(asOf),
    staleTime: FIVE_MINUTES,
  });
}

export function useRotation(asOf: string, level: RotationLevel) {
  return useQuery({
    queryKey: ["market-tabs", "rotation", level, asOf],
    queryFn: () => fetchRotation(asOf, level),
    enabled: Boolean(asOf),
    staleTime: FIVE_MINUTES,
  });
}
