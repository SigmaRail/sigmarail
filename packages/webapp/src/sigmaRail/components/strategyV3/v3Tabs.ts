/**
 * The same strategy open in two tabs (issue #476): what another tab changed, in a few words.
 * Edits are compared item by item, the same items the merge uses (ADR 0026).
 */
import { changedItems, describeItemKey, items } from "./v3Merge";
import type { V3Document } from "./v3Document";

function paramValue(spec: unknown): string | null {
  const value = (spec as { value?: unknown } | null)?.value;
  return typeof value === "number" || typeof value === "string" || typeof value === "boolean" ? String(value) : null;
}

/** "rs_min 80 → 85, Alpha rule a2": what `theirs` changed relative to `mine`. */
export function describeTabChanges(mine: V3Document, theirs: V3Document, limit = 3): string {
  const keys = [...changedItems(mine, theirs)];
  const before = items(mine);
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
