/**
 * expressionText: a version 3 expression as text, read and written by the Spec on the server
 * (ADR 0107 rules 1, 3, 5 and 6). Studio holds no parser or printer: the Expression editor dialog
 * asks `sigmarailExpressionPrint` for a stored node's text when it opens, and
 * `sigmarailExpressionParse` for the tree, result type and diagnostics of what the author types.
 */

import type { V3Document, V3Expr } from "../components/strategyV3/v3Document";
import { getActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse } from "./httpErrors";

export const PARSE_EXPRESSION_QUERY = `query ParseSigmaRailExpression($tenantId: ID!, $text: String!, $site: String!, $document: GenericScalar!) {
  sigmarailExpressionParse(tenantId: $tenantId, text: $text, site: $site, document: $document)
}`;

export const PRINT_EXPRESSION_QUERY = `query PrintSigmaRailExpression($tenantId: ID!, $expression: GenericScalar!) {
  sigmarailExpressionPrint(tenantId: $tenantId, expression: $expression)
}`;

/** `[start, end)` character offsets into the text a diagnostic is about. */
export type TextSpan = [number, number];

export type ExpressionDiagnostic = {
  code: string;
  path: string;
  message: string;
  rule_id?: string | null;
  span: TextSpan | null;
};

export type ParsedExpression = {
  /** The expression as the document stores it; null when the text does not read. */
  tree: V3Expr | null;
  /** "bool", "number" or "string"; null when the check could not type it. */
  result_type: string | null;
  diagnostics: ExpressionDiagnostic[];
};

/** `writable` false: the node has no exact text form and opens read-only, with `reason`. */
export type PrintedExpression = { writable: boolean; text: string | null; reason: string | null };

type GraphQLResponse = { data?: Record<string, unknown>; errors?: Array<{ message?: string }> };

async function graphql<T>(field: string, query: string, variables: Record<string, unknown>, signal?: AbortSignal): Promise<T> {
  const tenantId = getActiveTenantId();
  if (!tenantId) throw new Error("No active tenant");
  const response = await authenticatedFetch("/api/graphql/", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    signal,
    body: JSON.stringify({ query, variables: { tenantId, ...variables } }),
  });
  const payload = (await response.json().catch(() => null)) as GraphQLResponse | null;
  if (!response.ok) throw failedResponse(response, payload);
  if (payload?.errors?.length) {
    throw new Error(payload.errors.map((error) => error.message || "The request failed").join("; "));
  }
  const value = payload?.data?.[field] as T | undefined;
  if (value == null) throw new Error("The server returned no answer");
  return value;
}

/** Read `text` and run the check `document` runs at `site`, e.g. `universe.query.where` (ADR 0107 rule 5). */
export function parseExpression(
  text: string,
  site: string,
  document: V3Document,
  signal?: AbortSignal,
): Promise<ParsedExpression> {
  return graphql("sigmarailExpressionParse", PARSE_EXPRESSION_QUERY, { text, site, document }, signal);
}

/** Write a stored node as text, exactly, or say why it can't be (ADR 0107 rule 3). */
export function printExpression(expression: V3Expr, signal?: AbortSignal): Promise<PrintedExpression> {
  return graphql("sigmarailExpressionPrint", PRINT_EXPRESSION_QUERY, { expression }, signal);
}

/** JSON with object keys sorted, so two trees compare by content and not by key order. */
export function canonicalTree(value: unknown): string {
  return JSON.stringify(value, (_key, v: unknown) =>
    v && typeof v === "object" && !Array.isArray(v)
      ? Object.fromEntries(Object.entries(v as Record<string, unknown>).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)))
      : v,
  );
}

/** True when two trees are the same expression, whatever their key order. */
export function sameTree(a: unknown, b: unknown): boolean {
  return canonicalTree(a) === canonicalTree(b);
}
