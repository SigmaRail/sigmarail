import type { V3Authoring } from "./v3Document";

/** The row fields an expression (or any part of a document) references, by name. */
export function rowFieldsIn(value: unknown, out: Set<string> = new Set()): Set<string> {
  if (Array.isArray(value)) {
    for (const item of value) rowFieldsIn(item, out);
  } else if (value && typeof value === "object") {
    const node = value as Record<string, unknown>;
    if (node.type === "ref" && node.ns === "row" && typeof node.field === "string") out.add(node.field);
    for (const child of Object.values(node)) rowFieldsIn(child, out);
  }
  return out;
}

/** Each row field's served plain name (ADR 0082 `title`), by name. */
export function rowFieldTitles(authoring: V3Authoring): Map<string, string> {
  return new Map(authoring.fields.filter((f) => f.ns === "row" && f.title).map((f) => [f.name, f.title!]));
}

// A quoted literal is kept as written; any other word is a candidate field name.
const WORDS = /"[^"]*"|[A-Za-z_][A-Za-z0-9_]*/g;

/**
 * The Spec's sentence with each referenced row field read by its plain name (#831): the
 * describer names a row field as stored ("adv20_dollar"), and the served title is what a person
 * reads. Only fields the expression references are replaced, as whole words, so no other word of
 * the sentence changes; a field with no served title stays as stored.
 */
export function withPlainFieldNames(text: string, fields: Set<string>, titles: Map<string, string>): string {
  if (!fields.size) return text;
  return text.replace(WORDS, (word) => (fields.has(word) ? (titles.get(word) ?? word) : word));
}
