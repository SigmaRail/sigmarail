/** API client for version 3 strategy authoring (/api/strategy/v3/*; ADR 0025). */

import type { V3Authoring, V3Diagnostic, V3Document, V3RuleDescriptions } from "../components/strategyV3/v3Document";
import type { UniverseRangeSummary, UniverseSectorMetricSummary } from "../types";
import { authenticatedFetch } from "./authenticatedFetch";
import { readResponse } from "./httpErrors";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  headers.set("Accept", "application/json");
  if (init?.body) headers.set("Content-Type", "application/json");
  const res = await authenticatedFetch(path, { ...init, headers });
  return (await readResponse(res)) as T;
}

export function fetchV3Authoring(): Promise<V3Authoring> {
  return request<V3Authoring>("/api/strategy/v3/authoring");
}

export type V3ValidationResult = {
  valid: boolean;
  diagnostics: V3Diagnostic[];
  /** Rule descriptions keyed `<slot>.rule.<id>`. */
  rules?: V3RuleDescriptions;
  /** Expression descriptions keyed by editor path (Spec `describe_expressions`); absent from older servers. */
  expressions?: Record<string, string>;
};

export function validateV3Document(document: V3Document): Promise<V3ValidationResult> {
  return request("/api/strategy/v3/validate", { method: "POST", body: JSON.stringify({ document }) });
}

/** One sector of a v3 Universe sector summary (screener `rs_rating` and `atr_14_pct`). */
export type V3SectorMetrics = {
  count: number;
  rs_rating: UniverseSectorMetricSummary | null;
  atr_14_pct: UniverseSectorMetricSummary | null;
};

export type V3UniverseMembers = {
  /** The session the rows are for: the last one on or before `requested_as_of`; null if none. */
  as_of: string | null;
  requested_as_of: string;
  /** The query's `fields`, in declared order: the columns of `rows`. */
  fields: string[];
  rows: Record<string, unknown>[];
  count: number;
  sql_hash: string | null;
  sectors: {
    as_of: string;
    count: number;
    universe: V3SectorMetrics;
    /**
     * Each sector with its members' tickers, by the screener row of the session: the rows filter
     * by sector through these, so the query need not return `sector` (#1207).
     */
    sectors: Array<V3SectorMetrics & { sector: string; tickers: string[] }>;
  } | null;
};

/** The Universe query's rows and sector summary on one session, as a run captures them (#193). */
export function fetchV3UniverseMembers(document: V3Document, asOf: string): Promise<V3UniverseMembers> {
  return request("/api/strategy/v3/universe/members", {
    method: "POST",
    body: JSON.stringify({ document, as_of: asOf }),
  });
}

/** The most sessions the history serves one by one; a longer window is sampled to this many (#881). */
export const UNIVERSE_HISTORY_MAX_POINTS = 260;

/**
 * Members and members by sector per session over a window. Up to a year (260 sessions) every
 * session is served; a longer window is sampled evenly until #881 serves buckets.
 */
export function fetchV3UniverseHistory(
  document: V3Document,
  window: { start_date: string; end_date: string },
): Promise<UniverseRangeSummary> {
  return request("/api/strategy/v3/universe/history", {
    method: "POST",
    body: JSON.stringify({ document, ...window, max_points: UNIVERSE_HISTORY_MAX_POINTS }),
  });
}
