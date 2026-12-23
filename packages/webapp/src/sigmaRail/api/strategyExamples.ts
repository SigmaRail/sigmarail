/**
 * The example strategies the Spec serves (ADR 0074). Studio sends the same query document as the
 * SigmaRail MCP tool GetSigmaRailStrategyExamples
 * (packages/mcp-server/operations/get-sigmarail-strategy-examples.graphql).
 */

import { isV3Document, type V3Document } from "../components/strategyV3/v3Document";
import { getActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse } from "./httpErrors";

export const EXAMPLES_QUERY = `query GetSigmaRailStrategyExamples($tenantId: ID!) {
  sigmarailStrategyExamples(tenantId: $tenantId)
}`;

/** One served example: its name and description are the Spec's, and `document` is complete. */
export type StrategyExample = { id: string; name: string; description: string; document: V3Document };

type GraphQLResponse = {
  data?: { sigmarailStrategyExamples?: { examples?: unknown } | null };
  errors?: Array<{ message?: string }>;
};

function isExample(value: unknown): value is StrategyExample {
  if (!value || typeof value !== "object") return false;
  const row = value as Record<string, unknown>;
  return (
    typeof row.id === "string" &&
    typeof row.name === "string" &&
    Boolean(row.name) &&
    typeof row.description === "string" &&
    isV3Document(row.document)
  );
}

/** The examples in the served order. An answer without the list fails: it never reads as "none". */
export async function fetchStrategyExamples(): Promise<StrategyExample[]> {
  const tenantId = getActiveTenantId();
  if (!tenantId) throw new Error("No active tenant");
  const response = await authenticatedFetch("/api/graphql/", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({ query: EXAMPLES_QUERY, variables: { tenantId } }),
  });
  const payload = (await response.json().catch(() => null)) as GraphQLResponse | null;
  if (!response.ok) throw failedResponse(response, payload);
  if (payload?.errors?.length) {
    throw new Error(payload.errors.map((error) => error.message || "GraphQL request failed").join("; "));
  }
  const examples = payload?.data?.sigmarailStrategyExamples?.examples;
  if (!Array.isArray(examples)) throw new Error("The examples were not in the answer");
  return examples.filter(isExample);
}
