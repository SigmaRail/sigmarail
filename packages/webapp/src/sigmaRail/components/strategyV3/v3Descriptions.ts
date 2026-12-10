/**
 * Descriptions from a check describe the document that was checked. While the author edits,
 * loads another tab's edits or reverts, the next check is still on its way, so a description
 * is shown only for an item that is the same now as in the checked document (issue #513).
 * Anything else falls back to what the editor can say from the value itself.
 */
import { changedItems } from "./v3Merge";
import type { V3Diagnostic, V3Document } from "./v3Document";

/** The merge item an editor or description path belongs to; null when it maps to none. */
export function itemOfPath(path: string): string | null {
  if (path.startsWith("universe.query")) return "universe.query";
  const rules = /^(universe|alpha|portfolio|risk|execution)\.rules\[id=([^\]]+)\]/.exec(path);
  if (rules) return `${rules[1]}.rule.${rules[2]}`;
  const rule = /^(universe|alpha|portfolio|risk|execution)\.rule\.([^.[]+)/.exec(path);
  if (rule) return `${rule[1]}.rule.${rule[2]}`;
  const named = /^(portfolio\.allocation|defs|params)\.([^.[:]+)/.exec(path);
  if (named) return `${named[1]}.${named[2]}`;
  return null;
}

/** The descriptions that still hold for `current`, given the document they were made for. */
export function currentDescriptions<T>(
  descriptions: Record<string, T>,
  checked: V3Document | null,
  current: V3Document | null,
  /**
   * While the next check runs, a changed item keeps its last description through `whileChecking`
   * (#871): the sentence doesn't vanish for a second and leave raw node names. Without it, a
   * changed item has none until its check returns.
   */
  whileChecking?: (text: T) => T,
): Record<string, T> {
  if (!checked || !current || checked === current) return descriptions;
  const stale = changedItems(checked, current);
  if (!stale.size) return descriptions;
  const out: Record<string, T> = {};
  for (const [path, text] of Object.entries(descriptions)) {
    const item = itemOfPath(path);
    if (item !== null && !stale.has(item)) out[path] = text;
    else if (whileChecking) out[path] = whileChecking(text);
  }
  return out;
}

/** A rule's last sentence, marked as being checked again (#871). */
export const UPDATING_SUFFIX = " (updating…)";
export const markUpdating = (text: string) => (text.endsWith(UPDATING_SUFFIX) ? text : `${text}${UPDATING_SUFFIX}`);

/**
 * The check's diagnostics that still hold for `current`: those on an item changed since the
 * check wait for the next one. A diagnostic on no single item (a slot with no rules, say) stays.
 */
export function currentDiagnostics(
  diagnostics: V3Diagnostic[],
  checked: V3Document | null,
  current: V3Document | null,
): V3Diagnostic[] {
  if (!checked || !current || checked === current) return diagnostics;
  const stale = changedItems(checked, current);
  if (!stale.size) return diagnostics;
  return diagnostics.filter((d) => {
    const item = itemOfPath(d.path);
    return item === null || !stale.has(item);
  });
}
