/**
 * screenToV3: a Screens screen as a version 3 Universe query, converted by the Spec on the server
 * (ADR 0071 rule 7, #624). Studio sends the screen as Screens holds it and shows the answer as
 * served: the query, or why the screen can't be one.
 */

import type { V3Query } from "../components/strategyV3/v3Document";
import { getActiveTenantId } from "../lib/tenantRequest";
import type { UniverseQueryV1 } from "../types";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse } from "./httpErrors";

export const SCREEN_TO_V3_QUERY = `query SigmaRailScreenToV3Query($tenantId: ID!, $spec: GenericScalar!) {
  sigmarailScreenToV3Query(tenantId: $tenantId, spec: $spec)
}`;

/**
 * The server's answer. A refusal's `reason` is the Spec's words and ends with where in the screen
 * it is, e.g. "(filter 2)"; `field` and `place` say the same for a reader that wants them apart.
 */
export type ScreenToV3Answer =
  | { usable: true; query: V3Query }
  | { usable: false; code: string; reason: string; field: string | null; place: string | null };

type GraphQLResponse = { data?: { sigmarailScreenToV3Query?: unknown }; errors?: Array<{ message?: string }> };

export async function fetchScreenToV3Query(spec: UniverseQueryV1, signal?: AbortSignal): Promise<ScreenToV3Answer> {
  const tenantId = getActiveTenantId();
  if (!tenantId) throw new Error("No active tenant");
  const response = await authenticatedFetch("/api/graphql/", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    signal,
    body: JSON.stringify({ query: SCREEN_TO_V3_QUERY, variables: { tenantId, spec } }),
  });
  const payload = (await response.json().catch(() => null)) as GraphQLResponse | null;
  if (!response.ok) throw failedResponse(response, payload);
  if (payload?.errors?.length) {
    throw new Error(payload.errors.map((error) => error.message || "The conversion request failed").join("; "));
  }
  const answer = payload?.data?.sigmarailScreenToV3Query as ScreenToV3Answer | undefined;
  if (!answer || typeof answer.usable !== "boolean") throw new Error("The server returned no conversion");
  return answer;
}
