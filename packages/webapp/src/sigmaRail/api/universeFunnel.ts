/**
 * universeFunnel: the funnel of a version 3 document's Universe query on one date (#272, ADR 0054
 * rule 3). Studio sends the same query document as the SigmaRail MCP tool PreviewSigmaRailScreen
 * (packages/mcp-server/operations/preview-sigmarail-screen.graphql) with its `document` form, so
 * both show the same counts.
 */

import { getActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse } from "./httpErrors";

export const PREVIEW_SCREEN_QUERY = `query PreviewSigmaRailScreen($tenantId: ID!, $spec: GenericScalar, $document: GenericScalar, $asOf: String!) {
  sigmarailScreenPreview(tenantId: $tenantId, spec: $spec, document: $document, asOf: $asOf)
}`;

/** One line of the Universe query's top-level `all`, in order. */
export type UniverseFunnelLine = {
  /** Where the line is in the document, e.g. "universe.query.where.items[0]". */
  path: string;
  /** The condition in the document's words. */
  text: string;
  /** Rows left once this line and the lines before it apply. */
  after: number;
  /** Rows only this line removes. */
  removes_alone: number;
  /** True when the line removes no rows on its own. */
  redundant: boolean;
  true: number;
  false: number;
  /** Rows where the line has no value (missing data). */
  unknown: number;
};

export type UniverseFunnel = {
  as_of: string;
  rows_scanned: number;
  lines: UniverseFunnelLine[];
  matched: number;
  limit: number | null;
  members: number;
};

type GraphQLResponse = { data?: { sigmarailScreenPreview?: unknown }; errors?: Array<{ message?: string }> };

/** The reader's own error, kept plain for the person: an invalid query or a scan past its time limit. */
export class UniverseFunnelError extends Error {
  constructor(
    message: string,
    readonly code: string,
    /** What was wrong with the query, each with its own code. */
    readonly diagnostics?: unknown,
  ) {
    super(message);
    this.name = "UniverseFunnelError";
  }
}

export async function fetchUniverseFunnel(document: unknown, asOf: string, signal?: AbortSignal): Promise<UniverseFunnel> {
  const tenantId = getActiveTenantId();
  if (!tenantId) throw new Error("No active tenant");
  const response = await authenticatedFetch("/api/graphql/", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    signal,
    body: JSON.stringify({
      query: PREVIEW_SCREEN_QUERY,
      variables: { tenantId, spec: null, document, asOf },
    }),
  });
  const payload = (await response.json().catch(() => null)) as GraphQLResponse | null;
  if (!response.ok) throw failedResponse(response, payload);
  if (payload?.errors?.length) {
    throw new Error(payload.errors.map((error) => error.message || "The funnel request failed").join("; "));
  }
  const funnel = payload?.data?.sigmarailScreenPreview as (UniverseFunnel & { error?: string; code?: string; diagnostics?: unknown }) | undefined;
  if (!funnel) throw new Error("The server returned no funnel");
  if (funnel.code) throw new UniverseFunnelError(funnel.error || funnel.code, funnel.code, funnel.diagnostics);
  return funnel;
}
