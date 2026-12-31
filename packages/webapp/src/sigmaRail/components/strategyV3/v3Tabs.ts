/**
 * The same strategy open in two tabs (issue #476): what another tab changed, in a few words,
 * and how its edits are taken into this tab's. Edits are compared item by item, the same items
 * the merge uses (ADR 0026).
 *
 * The two tabs may have started from different saves (one has taken in a newer save the other
 * has not yet seen), so the other tab's edits are measured from its own base and this tab's
 * from its own. Only items the other tab edited can change here.
 */
import {
  canonical,
  changedItems,
  describeItemKey,
  fromItems,
  isRuleOrder,
  items,
  mergeDocuments,
  type V3MergeResult,
} from "./v3Merge";
import type { V3Document, V3FieldMeta } from "./v3Document";
import { modelFieldName, servedLabel } from "../../lib/servedTitle";

/** Items the other tab edited (from `theirBase` to `theirs`) that differ from this tab's `mine`. */
export function otherTabEdits(theirBase: V3Document, theirs: V3Document, mine: V3Document): string[] {
  const t = items(theirs);
  const m = items(mine);
  const differs = (key: string) => key in t !== key in m || canonical(t[key]) !== canonical(m[key]);
  return [...changedItems(theirBase, theirs)].filter(differs).sort();
}

function paramValue(spec: unknown): string | null {
  const value = (spec as { value?: unknown } | null)?.value;
  return typeof value === "number" || typeof value === "string" || typeof value === "boolean" ? String(value) : null;
}

/** A literal expression's value as text (`{type: "lit", value: 50}` → "50"); null for anything else. */
function literalValue(expr: unknown): string | null {
  const node = expr as { type?: unknown } | null;
  return node?.type === "lit" ? paramValue(node) : null;
}

const QUERY_PARTS: Record<string, string> = {
  where: "Universe filters",
  order_by: "Universe order",
  fields: "Universe fields",
  from: "Universe source",
};

/** What changed inside the Universe query: "limit 50 → 40", or the part's name (issue #513). */
function describeQueryChange(before: unknown, after: unknown): string[] {
  const b = (before ?? {}) as Record<string, unknown>;
  const a = (after ?? {}) as Record<string, unknown>;
  const parts: string[] = [];
  for (const field of [...new Set([...Object.keys(b), ...Object.keys(a)])].sort()) {
    if (canonical(b[field] ?? null) === canonical(a[field] ?? null)) continue;
    const from = literalValue(b[field]);
    const to = literalValue(a[field]);
    if (field === "limit") {
      parts.push(`limit ${from ?? (b[field] == null ? "none" : "expression")} → ${to ?? (a[field] == null ? "none" : "expression")}`);
    } else {
      // A part with no words here reads by its exact name, marked, never with spaces for underscores (#1004).
      parts.push(QUERY_PARTS[field] ?? `Universe query ${servedLabel({ text: field, exact: field, source: "none" })}`);
    }
  }
  return parts.length ? parts : ["Universe query"];
}

/**
 * "min_rs 80 → 85, limit 50 → 40, Alpha rule “a2”": what the other tab changed that this tab does
 * not have. Each change reads from the value this tab holds now, saved or not, to theirs (#548).
 */
export function describeTabChanges(
  theirBase: V3Document,
  theirs: V3Document,
  mine: V3Document,
  limit = 3,
  allocationFields?: V3FieldMeta[],
): string {
  const keys = otherTabEdits(theirBase, theirs, mine).filter((k) => !isRuleOrder(k));
  const before = items(mine);
  const after = items(theirs);
  const all = keys.flatMap((key) => {
    if (key.startsWith("params.")) {
      const from = paramValue(before[key]);
      const to = paramValue(after[key]);
      const name = key.slice(7);
      if (from !== null && to !== null) return [`${name} ${from} → ${to}`];
    }
    if (key.startsWith("portfolio.allocation.")) {
      const from = literalValue(before[key]);
      const to = literalValue(after[key]);
      const name = servedLabel(modelFieldName(allocationFields, "allocation", key.slice(21)));
      if (from !== null && to !== null) return [`${name} ${from} → ${to}`];
    }
    if (key === "universe.query") return describeQueryChange(before[key], after[key]);
    if (key === "name") return [`name “${String(after[key] ?? "")}”`];
    return [describeItemKey(key, allocationFields)];
  });
  const parts = all.slice(0, limit);
  if (all.length > limit) parts.push(`${all.length - limit} more`);
  return parts.join(", ");
}

/**
 * Take the other tab's edits into this tab's document. An item they edited takes their value
 * when this tab still has the value they started from; when this tab's value differs (its own
 * edit, or a newer save it has taken in) and theirs differs too, it is a conflict. Every other
 * item stays as it is here, whichever saves either tab started from.
 */
export function mergeOtherTab(
  mine: V3Document,
  theirBase: V3Document,
  theirs: V3Document,
): V3MergeResult & { changed: Set<string> } {
  const theirEdits = changedItems(theirBase, theirs);
  const m = items(mine);
  const t = items(theirs);
  const tb = items(theirBase);
  // Both sides start from this tab's document; only the items they edited differ, and for those
  // the merge base is the value they started from.
  const mergeBase = { ...m };
  const onto = { ...m };
  for (const key of theirEdits) {
    if (key in t) onto[key] = t[key];
    else delete onto[key];
    if (key in tb) mergeBase[key] = tb[key];
    else delete mergeBase[key];
  }
  const paramOrder = [...Object.keys(mine.params), ...Object.keys(theirs.params)];
  const defOrder = [...Object.keys(mine.defs), ...Object.keys(theirs.defs)];
  const result = mergeDocuments(
    fromItems(mergeBase, paramOrder, defOrder),
    mine,
    fromItems(onto, paramOrder, defOrder),
  );
  return { ...result, changed: new Set(otherTabEdits(theirBase, theirs, mine)) };
}
