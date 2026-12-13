/**
 * conditionCounts: a version 3 query's conditions counted on every session of a period (#1143,
 * ADR 0114), the same operation as the SigmaRail MCP tool GetSigmaRailQueryConditionCounts
 * (packages/mcp-server/operations/get-sigmarail-query-condition-counts.graphql), so the Studio
 * charts and an agent read the same numbers.
 */

import { getActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse } from "./httpErrors";

export const QUERY_CONDITION_COUNTS = `query GetSigmaRailQueryConditionCounts($tenantId: ID!, $query: GenericScalar!, $start: String!, $end: String!, $params: GenericScalar, $bucket: String, $base: GenericScalar, $groupBy: String) {
  sigmarailQueryConditionCounts(tenantId: $tenantId, query: $query, start: $start, end: $end, params: $params, bucket: $bucket, base: $base, groupBy: $groupBy)
}`;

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
};

export type ConditionCounts = {
  start: string;
  end: string;
  bucket: string;
  limit: number | null;
  summary: { sessions: number; counted: number; not_counted: number };
  series: ConditionCountsSeries;
};

/** A refusal with its code (`query_time_limit`, `query_memory_limit`, `invalid_universe_query`). */
export class ConditionCountsRefused extends Error {
  constructor(
    message: string,
    readonly code: string,
  ) {
    super(message);
    this.name = "ConditionCountsRefused";
  }
}

type GraphQLResponse = { data?: { sigmarailQueryConditionCounts?: unknown }; errors?: Array<{ message?: string }> };

export async function fetchConditionCounts(
  query: unknown,
  period: { start: string; end: string },
  params?: Record<string, unknown> | null,
  signal?: AbortSignal,
): Promise<ConditionCounts> {
  const tenantId = getActiveTenantId();
  if (!tenantId) throw new Error("No active tenant");
  const response = await authenticatedFetch("/api/graphql/", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    signal,
    body: JSON.stringify({
      query: QUERY_CONDITION_COUNTS,
      variables: { tenantId, query, start: period.start, end: period.end, params: params ?? null },
    }),
  });
  const payload = (await response.json().catch(() => null)) as GraphQLResponse | null;
  if (!response.ok) throw failedResponse(response, payload);
  if (payload?.errors?.length) {
    throw new Error(payload.errors.map((error) => error.message || "The counts request failed").join("; "));
  }
  const answer = payload?.data?.sigmarailQueryConditionCounts as (ConditionCounts & { error?: string; code?: string }) | undefined;
  if (!answer) throw new Error("The server returned no counts");
  if (answer.code) throw new ConditionCountsRefused(answer.error || answer.code, answer.code);
  return answer;
}
