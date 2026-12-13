/**
 * expressionText: a version 3 expression as text, read and written by the Spec on the server
 * (ADR 0107 rules 1, 3, 5 and 6). Studio holds no parser or printer: the Expression editor dialog
 * asks `sigmarailExpressionPrint` for a stored node's text when it opens, and
 * `sigmarailExpressionParse` for the tree, result type, diagnostics and sentence of what the author
 * types, and `sigmarailExpressionComplete` for the word under the caret and the names it could be.
 */

import type { V3Document, V3Expr } from "../components/strategyV3/v3Document";
import { getActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse } from "./httpErrors";

import { COMPLETE_EXPRESSION_QUERY, PARSE_EXPRESSION_QUERY, PRINT_EXPRESSION_QUERY } from "./expressionQueries";

export { COMPLETE_EXPRESSION_QUERY, PARSE_EXPRESSION_QUERY, PRINT_EXPRESSION_QUERY };

/** How long a call waits before it counts as the server not answering. */
export const EXPRESSION_TIMEOUT_MS = 15_000;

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
  /** The expression in words, as the strategy's rows describe it; null unless there are no diagnostics. */
  sentence: string | null;
};

/** A name the word under the caret could be; `text` is its exact spelling. */
export type ServedSuggestion = {
  text: string;
  ns: string;
  name: string;
  title: string | null;
  meaning: string | null;
};

export type CompletedExpression = {
  /** The characters a suggestion replaces; null when the caret is not on a name. */
  word: TextSpan | null;
  suggestions: ServedSuggestion[];
};

/** `writable` false: the node has no exact text form and opens read-only, with `reason`. */
export type PrintedExpression = { writable: boolean; text: string | null; reason: string | null };

type GraphQLResponse = { data?: Record<string, unknown>; errors?: Array<{ message?: string }> };

/**
 * Why a call failed: the server didn't answer (unreachable, a failed HTTP status, or no answer in
 * time), it returned a GraphQL error, or its answer was empty or not the shape the field serves.
 */
export type ExpressionFailure = "network" | "server_error" | "empty";

export class ExpressionCallError extends Error {
  readonly kind: ExpressionFailure;

  constructor(kind: ExpressionFailure, message: string) {
    super(message);
    this.name = "ExpressionCallError";
    this.kind = kind;
  }
}

/** The failure kind of any error a call rejects with; an unknown error counts as no answer. */
export const failureKind = (error: unknown): ExpressionFailure =>
  error instanceof ExpressionCallError ? error.kind : "network";

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

async function graphql<T>(
  field: string,
  query: string,
  variables: Record<string, unknown>,
  valid: (value: Record<string, unknown>) => boolean,
  signal?: AbortSignal,
): Promise<T> {
  const tenantId = getActiveTenantId();
  if (!tenantId) throw new Error("No active tenant");
  // The caller's abort cancels the call; the timeout turns a silent server into a failure.
  const call = new AbortController();
  const cancel = () => call.abort();
  signal?.addEventListener("abort", cancel);
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    call.abort();
  }, EXPRESSION_TIMEOUT_MS);
  try {
    let response: Response;
    let payload: GraphQLResponse | null;
    try {
      response = await authenticatedFetch("/api/graphql/", {
        method: "POST",
        headers: { Accept: "application/json", "Content-Type": "application/json" },
        signal: call.signal,
        body: JSON.stringify({ query, variables: { tenantId, ...variables } }),
      });
      payload = (await response.json().catch(() => null)) as GraphQLResponse | null;
    } catch (error) {
      if (signal?.aborted && !timedOut) throw error;
      throw new ExpressionCallError("network", "The server didn't answer");
    }
    if (payload?.errors?.length) {
      throw new ExpressionCallError(
        "server_error",
        payload.errors.map((error) => error.message || "The request failed").join("; "),
      );
    }
    if (!response.ok) {
      // A 500 is the server's own error; a gateway's 502 to 504, or no route, is no answer.
      throw new ExpressionCallError(response.status === 500 ? "server_error" : "network", failedResponse(response, payload).message);
    }
    const value = payload?.data?.[field];
    if (!isObject(value) || !valid(value)) throw new ExpressionCallError("empty", "The server returned no answer");
    return value as T;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", cancel);
  }
}

const isSpan = (value: unknown) =>
  Array.isArray(value) && value.length === 2 && value.every((n) => Number.isInteger(n));

/** Read `text` and run the check `document` runs at `site`, e.g. `universe.query.where` (ADR 0107 rule 5). */
export function parseExpression(
  text: string,
  site: string,
  document: V3Document,
  signal?: AbortSignal,
): Promise<ParsedExpression> {
  return graphql<ParsedExpression>(
    "sigmarailExpressionParse",
    PARSE_EXPRESSION_QUERY,
    { text, site, document },
    (value) => "tree" in value && Array.isArray(value.diagnostics),
    signal,
  ).then((answer) => ({ ...answer, sentence: typeof answer.sentence === "string" ? answer.sentence : null }));
}

/** Write a stored node as text, exactly, or say why it can't be (ADR 0107 rule 3). */
export function printExpression(expression: V3Expr, signal?: AbortSignal): Promise<PrintedExpression> {
  return graphql(
    "sigmarailExpressionPrint",
    PRINT_EXPRESSION_QUERY,
    { expression },
    (value) => typeof value.writable === "boolean",
    signal,
  );
}

/**
 * The word at `caret` and the names it could be at `site`, each with its exact spelling
 * (ADR 0107 rule 6): Studio keeps no spelling rules of its own.
 */
export function completeExpression(
  text: string,
  caret: number,
  site: string,
  document: V3Document,
  signal?: AbortSignal,
): Promise<CompletedExpression> {
  return graphql(
    "sigmarailExpressionComplete",
    COMPLETE_EXPRESSION_QUERY,
    { text, caret, site, document },
    (value) => (value.word === null || isSpan(value.word)) && Array.isArray(value.suggestions),
    signal,
  );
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
