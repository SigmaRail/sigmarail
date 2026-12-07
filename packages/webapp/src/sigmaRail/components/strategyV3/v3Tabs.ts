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
  items,
  mergeDocuments,
  type V3MergeResult,
} from "./v3Merge";
import type { V3Document } from "./v3Document";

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

/** "min_rs 80 → 85, Alpha rule a2": what the other tab changed that this tab does not have. */
export function describeTabChanges(theirBase: V3Document, theirs: V3Document, mine: V3Document, limit = 3): string {
  const keys = otherTabEdits(theirBase, theirs, mine).filter((k) => !k.endsWith(".order"));
  const before = items(theirBase);
  const after = items(theirs);
  const parts = keys.slice(0, limit).map((key) => {
    if (key.startsWith("params.")) {
      const from = paramValue(before[key]);
      const to = paramValue(after[key]);
      const name = key.slice(7);
      if (from !== null && to !== null) return `${name} ${from} → ${to}`;
    }
    if (key === "name") return `name “${String(after[key] ?? "")}”`;
    return describeItemKey(key);
  });
  if (keys.length > limit) parts.push(`${keys.length - limit} more`);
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
