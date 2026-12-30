/**
 * runFacts: the one reader of a version 3 run's results (ADR 0061 rule 4). Studio sends the same
 * query document as the SigmaRail MCP tool GetSigmaRailRunFacts
 * (packages/mcp-server/operations/get-sigmarail-run-facts.graphql), so both show the same numbers.
 */

import { getActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse } from "./httpErrors";

export const RUN_FACTS_QUERY = `query GetSigmaRailRunFacts($tenantId: ID!, $run: String!, $view: String!, $from: String, $to: String, $tickers: [String!], $cursor: String, $entrySession: String) {
  runFacts(tenantId: $tenantId, run: $run, view: $view, from: $from, to: $to, tickers: $tickers, cursor: $cursor, entrySession: $entrySession)
}`;

export const RUN_FACTS_VIEWS = ["overview", "universe", "alpha", "portfolio", "risk", "execution"] as const;
export type RunFactsView = (typeof RUN_FACTS_VIEWS)[number];

export type RunFactsRequest = {
  run: string;
  view: RunFactsView;
  /** First session to read, YYYY-MM-DD. */
  from?: string;
  /** Last session to read, YYYY-MM-DD. */
  to?: string;
  /** Slot views only: keep these tickers' rows. */
  tickers?: string[];
  /** The previous page's `next_cursor`. */
  cursor?: string;
};

/** One page of a run view. Rows follow the view; see sigmarail.features.run_facts. */
export type RunFacts = {
  run_id: string;
  view: RunFactsView;
  source: string;
  sessions_total: number;
  first_session: string | null;
  last_session: string | null;
  from: string | null;
  to: string | null;
  next_cursor: string | null;
  page_limit: number;
  tickers: string[] | null;
  rows: Array<Record<string, unknown>>;
  evidence?: { status: string; sign_off_id: string | null; note?: string } | null;
  run_spec?: Record<string, unknown> | null;
  failure?: Record<string, unknown>;
  /** Paper runs: sessions whose record exists but can't be trusted, left out of `rows`. */
  unreadable?: RunFactsUnreadable[];
};

export type RunFactsUnreadable = { session?: string; line?: number; reason: string };

type GraphQLResponse = { data?: { runFacts?: unknown }; errors?: Array<{ message?: string }> };

export function runFactsVariables(tenantId: string, request: RunFactsRequest): Record<string, unknown> {
  return {
    tenantId,
    run: request.run,
    view: request.view,
    from: request.from ?? null,
    to: request.to ?? null,
    tickers: request.tickers?.length ? request.tickers : null,
    cursor: request.cursor ?? null,
  };
}

export async function fetchRunFacts(request: RunFactsRequest): Promise<RunFacts> {
  const tenantId = getActiveTenantId();
  if (!tenantId) throw new Error("No active tenant");
  const response = await authenticatedFetch("/api/graphql/", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({ query: RUN_FACTS_QUERY, variables: runFactsVariables(tenantId, request) }),
  });
  const payload = (await response.json().catch(() => null)) as GraphQLResponse | null;
  if (!response.ok) throw failedResponse(response, payload);
  if (payload?.errors?.length) {
    throw new Error(payload.errors.map((error) => error.message || "GraphQL request failed").join("; "));
  }
  const facts = payload?.data?.runFacts as (RunFacts & { error?: string; code?: string }) | undefined;
  if (!facts) throw new Error("The GraphQL server returned no run facts");
  if (facts.code) throw new Error(facts.error || facts.code);
  return facts;
}
