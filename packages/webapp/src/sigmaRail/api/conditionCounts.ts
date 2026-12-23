/**
 * conditionCounts: a version 3 query's conditions counted on every session of a period (#1143,
 * ADR 0114), the same operation as the SigmaRail MCP tool GetSigmaRailQueryConditionCounts
 * (packages/mcp-server/operations/get-sigmarail-query-condition-counts.graphql), so the Studio
 * charts and an agent read the same numbers.
 */

import { getActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse } from "./httpErrors";
import type { UniverseRangeSummary } from "../types";

export const QUERY_CONDITION_COUNTS = `query GetSigmaRailQueryConditionCounts($tenantId: ID!, $query: GenericScalar!, $start: String!, $end: String!, $params: GenericScalar, $defs: GenericScalar, $bucket: String, $base: GenericScalar, $groupBy: String) {
  sigmarailQueryConditionCounts(tenantId: $tenantId, query: $query, start: $start, end: $end, params: $params, defs: $defs, bucket: $bucket, base: $base, groupBy: $groupBy)
}`;

/** What the query is read with: the document's parameter values ({name: value}) and its `defs`, unchanged. */
export type ConditionCountsOptions = {
  params?: Record<string, unknown> | null;
  defs?: Record<string, unknown> | null;
  groupBy?: "sector";
  /** `session` for the charts (ADR 0114 rule 5: they group columns themselves); omitted, the reader picks (ADR 0053). */
  bucket?: "session";
  signal?: AbortSignal;
};

/** Each point's mean, least and most; `null` where the point has no counted session. */
export type CountStat = { mean: (number | null)[]; least: (number | null)[]; most: (number | null)[] };

/** One line of the query's `where`, its path relative to the query: `where.items[2]` or `where`. */
export type ConditionCountsLine = { path: string; text: string; left: CountStat; alone: CountStat; unknown: CountStat };

export type ConditionCountsSeries = {
  bucket: string;
  start: string[];
  end: string[];
  /** Calendar sessions in each point. */
  sessions: number[];
  /** Sessions with screener rows in each point; the rest are not counted. */
  counted: number[];
  query: Record<"scanned" | "matched" | "members" | "cut", CountStat>;
  lines: ConditionCountsLine[];
  /** With `groupBy: sector`: matched and members per sector at each point. */
  sectors?: Array<{ sector: string | null; matched: CountStat; members: CountStat }>;
};

export type ConditionCounts = {
  start: string;
  end: string;
  bucket: string;
  limit: number | null;
  summary: {
    sessions: number;
    counted: number;
    not_counted: number;
    query: Record<"scanned" | "matched" | "members" | "cut", { mean: number | null; least: number | null; most: number | null }>;
  };
  series: ConditionCountsSeries;
};

/** A refusal with its code (`query_time_limit`, `query_memory_limit`, `invalid_universe_query`). */
export class ConditionCountsRefused extends Error {
  constructor(
    message: string,
    readonly code: string,
    /** What was wrong with the query, each with its own code. */
    readonly diagnostics?: unknown,
  ) {
    super(message);
    this.name = "ConditionCountsRefused";
  }
}

type GraphQLResponse = { data?: { sigmarailQueryConditionCounts?: unknown }; errors?: Array<{ message?: string }> };

export async function fetchConditionCounts(
  query: unknown,
  period: { start: string; end: string },
  { params, defs, groupBy, bucket, signal }: ConditionCountsOptions = {},
): Promise<ConditionCounts> {
  const tenantId = getActiveTenantId();
  if (!tenantId) throw new Error("No active tenant");
  const response = await authenticatedFetch("/api/graphql/", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    signal,
    body: JSON.stringify({
      query: QUERY_CONDITION_COUNTS,
      variables: { tenantId, query, start: period.start, end: period.end, params: params ?? null, defs: defs ?? null, groupBy: groupBy ?? null, bucket: bucket ?? null },
    }),
  });
  const payload = (await response.json().catch(() => null)) as GraphQLResponse | null;
  if (!response.ok) throw failedResponse(response, payload);
  if (payload?.errors?.length) {
    throw new Error(payload.errors.map((error) => error.message || "The counts request failed").join("; "));
  }
  const answer = payload?.data?.sigmarailQueryConditionCounts as (ConditionCounts & { error?: string; code?: string; diagnostics?: unknown }) | undefined;
  if (!answer) throw new Error("The server returned no counts");
  if (answer.code) throw new ConditionCountsRefused(answer.error || answer.code, answer.code, answer.diagnostics);
  return answer;
}

/**
 * Membership history from the same operation (#1143 task 5, #881): the query's members at each
 * point of the period, and per sector. A point with no counted session is left out, never drawn
 * as zero; nothing is sampled (ADR 0053), each point is its sessions' mean.
 */
export function membershipFromCounts(counts: ConditionCounts): UniverseRangeSummary {
  const { series, summary } = counts;
  const members = series.query.members.mean;
  const kept = series.end.map((_, i) => i).filter((i) => members[i] != null);
  const sectorCounts: NonNullable<UniverseRangeSummary["sector_counts"]> = [];
  for (const s of series.sectors ?? []) {
    for (const i of kept) {
      const count = s.members.mean[i];
      if (count != null && count > 0) sectorCounts.push({ date: series.end[i]!, sector: s.sector ?? "Unknown", count });
    }
  }
  const stats = summary.query.members;
  return {
    start_date: counts.start,
    end_date: counts.end,
    dates: kept.map((i) => series.end[i]!),
    member_counts: kept.map((i) => members[i]!),
    summary: {
      trading_days: summary.sessions,
      avg_members_per_day: stats.mean,
      min_members_per_day: stats.least,
      max_members_per_day: stats.most,
      points: kept.length,
      sampled: false,
    },
    ...(series.sectors ? { sector_counts: sectorCounts } : {}),
  };
}
