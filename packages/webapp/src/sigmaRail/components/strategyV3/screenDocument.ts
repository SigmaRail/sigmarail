/**
 * A screen is a bare version 3 query (ADR 0113 rule 1). The Screener checks, counts and runs it
 * as the Universe query of a minimal version 3 document, so it goes through the same editor and
 * the same server calls as Strategy → Universe; this is the one place that wraps it.
 */

import { blankV3Document, type V3Document, type V3Query } from "./v3Document";

/** The screen's query as `universe.query` of a document with no parameters, definitions or rules. */
export function screenDocument(query: V3Query | null, name = "Screen"): V3Document {
  const doc = blankV3Document(name);
  return { ...doc, universe: { ...doc.universe, query } };
}

/** A new screen: the same query, and so the same columns, as a new Universe query. */
export function newScreenQuery(): V3Query {
  return blankV3Document("Screen").universe.query!;
}

/** True when `value` is a version 3 query: a built-in or saved screen as the server now serves it. */
export function isScreenQuery(value: unknown): value is V3Query {
  return Boolean(
    value && typeof value === "object" && (value as { type?: unknown }).type === "query" && (value as { version?: unknown }).version === 3,
  );
}

/** The query's field that reads `row.<field>` as it is, under whatever name the author gave it. */
export function fieldReading(query: V3Query | null | undefined, field: string): string | null {
  for (const [name, expr] of Object.entries(query?.fields ?? {})) {
    if (expr && expr.type === "ref" && expr.ns === "row" && expr.field === field) return name;
  }
  return null;
}
