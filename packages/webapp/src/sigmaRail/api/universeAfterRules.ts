/**
 * Members after the Universe rules for the document as edited (ADR 0097, #812). Studio sends the
 * same query as the SigmaRail MCP tool PreviewSigmaRailUniverseAfterRules.
 */

import type { V3Document } from "../components/strategyV3/v3Document";
import { getActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse } from "./httpErrors";

export const UNIVERSE_AFTER_RULES_QUERY = `query PreviewSigmaRailUniverseAfterRules($document: GenericScalar!, $startDate: String!, $endDate: String!, $asOf: String, $tenantId: ID!) {
  sigmarailUniverseAfterRules(document: $document, startDate: $startDate, endDate: $endDate, asOf: $asOf, tenantId: $tenantId)
}`;

export type AfterRulesRefusal = {
  code: "check_problems" | "once_rule" | "too_many_sessions" | string;
  reason: string;
  problems?: Array<{ code?: string; path?: string; message?: string }>;
};

export type AfterRulesPoint = {
  bucket_start: string;
  bucket_end: string;
  last_session: string;
  sessions: number;
  members_after_rules: number;
  members_after_rules_min: number;
  members_after_rules_max: number;
  query_members: number;
};

/** A rule with at least one effect on the row, and its effects (ADR 0097 rule 4). */
export type AfterRulesMatch = { id: string; effects: string[] };

export type AfterRulesRow = {
  ticker: string;
  included: boolean;
  matched: AfterRulesMatch[];
  statuses: Array<{ id: string; status: string }>;
  row?: Record<string, unknown>;
};

export type AfterRulesPreview = {
  start_date: string;
  end_date: string;
  sessions: number;
  bucket: string;
  series_label: string;
  points: AfterRulesPoint[];
  /** as_of is the session read; requested_as_of, only when different, the date asked for. */
  members: { as_of: string; requested_as_of?: string; count: number; fields: string[]; rows: AfterRulesRow[]; regime?: { score: number; on: boolean } } | null;
  note: string;
  regime_note: string | null;
};

export type AfterRulesResult = { refused: AfterRulesRefusal } | AfterRulesPreview;

export const isRefused = (result: AfterRulesResult): result is { refused: AfterRulesRefusal } =>
  Boolean((result as { refused?: unknown }).refused);

type GraphQLResponse = { data?: { sigmarailUniverseAfterRules?: AfterRulesResult | null }; errors?: Array<{ message?: string }> };

export async function fetchUniverseAfterRules(
  document: V3Document,
  window: { start_date: string; end_date: string },
  asOf: string | null,
): Promise<AfterRulesResult> {
  const tenantId = getActiveTenantId();
  if (!tenantId) throw new Error("No active tenant");
  const response = await authenticatedFetch("/api/graphql/", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({
      query: UNIVERSE_AFTER_RULES_QUERY,
      variables: { document, startDate: window.start_date, endDate: window.end_date, asOf, tenantId },
    }),
  });
  const payload = (await response.json().catch(() => null)) as GraphQLResponse | null;
  if (!response.ok) throw failedResponse(response, payload);
  if (payload?.errors?.length) {
    throw new Error(payload.errors.map((error) => error.message || "GraphQL request failed").join("; "));
  }
  const result = payload?.data?.sigmarailUniverseAfterRules;
  if (!result) throw new Error("No preview was returned");
  return result;
}

/**
 * The outcome of a row in the words of ADR 0097 rule 4, from its matched rules, each named by
 * its label when it has one (#812 review), else its id.
 */
export function outcomeWords(matched: readonly AfterRulesMatch[], labelOf: (id: string) => string | undefined = () => undefined): string {
  const ids = (kind: string) =>
    matched.filter((m) => m.effects.includes(kind)).map((m) => labelOf(m.id)?.trim() || m.id);
  const excluded = ids("exclude");
  if (excluded.length) return `Left out by: ${excluded.join(", ")}`;
  const included = ids("include");
  if (included.length) return `Kept by: ${included.join(", ")}`;
  return "No rule matched: not a member";
}
