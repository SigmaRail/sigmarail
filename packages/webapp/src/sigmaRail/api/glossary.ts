/**
 * The glossary of strategy concepts (ADR 0083, #682). Studio sends the same query document as
 * the SigmaRail MCP tool GetSigmaRailGlossary (packages/mcp-server/operations/get-sigmarail-glossary.graphql).
 */

import type { SpecGlossaryEntry } from "../learn/specContent";
import { getActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse } from "./httpErrors";

export const GLOSSARY_QUERY = `query GetSigmaRailGlossary($tenantId: ID!) {
  sigmarailGlossary(tenantId: $tenantId)
}`;

type GraphQLResponse = { data?: { sigmarailGlossary?: { entries?: SpecGlossaryEntry[] } | null }; errors?: Array<{ message?: string }> };

export async function fetchGlossary(): Promise<SpecGlossaryEntry[]> {
  const tenantId = getActiveTenantId();
  if (!tenantId) throw new Error("No active tenant");
  const response = await authenticatedFetch("/api/graphql/", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({ query: GLOSSARY_QUERY, variables: { tenantId } }),
  });
  const payload = (await response.json().catch(() => null)) as GraphQLResponse | null;
  if (!response.ok) throw failedResponse(response, payload);
  if (payload?.errors?.length) {
    throw new Error(payload.errors.map((error) => error.message || "GraphQL request failed").join("; "));
  }
  return payload?.data?.sigmarailGlossary?.entries ?? [];
}
