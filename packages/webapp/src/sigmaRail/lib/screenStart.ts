/**
 * Starting a screen from empty (#554): when a screen may run, the examples its formula boxes show,
 * and the plain words its controls use.
 */

/** True when a screen's `where` holds at least one condition (a filter), at any depth. */
export function hasCondition(node: unknown): boolean {
  if (!node || typeof node !== "object") return false;
  const n = node as { type?: unknown; items?: unknown; item?: unknown };
  if ((n.type === "all" || n.type === "any") && Array.isArray(n.items)) return n.items.some(hasCondition);
  if (n.type === "not") return hasCondition(n.item);
  return typeof n.type === "string";
}

/**
 * A screen runs once it has a filter, or when a person loaded one (a preset, template or saved
 * screen): an empty, unloaded screen would otherwise query the whole market (#416).
 */
export function screenCanRun(where: unknown, loaded: boolean): boolean {
  return loaded || hasCondition(where);
}

// Examples shown in the formula boxes. Each is accepted by the editor as typed and uses field
// names a person finds in the field browser (tests check both).
export const FILTER_FORMULA_EXAMPLE = "e.g. (close - sma50d) / sma50d >= 0.05";
export const FILTER_FORMULA_START = "close > sma50d";
export const PRESET_FORMULA_EXAMPLE = "e.g. close > sma50d AND rs_rating >= 80";

/** Plain hover text for the result controls: what each does, with no query or database terms. */
export const SCREEN_CONTROL_HINTS = {
  sortBy: "Sort by: choose the field or formula that ranks the stocks",
  sortDirection: (dir: "asc" | "desc") =>
    dir === "desc" ? "Highest first. Click for lowest first." : "Lowest first. Click for highest first.",
  keepTop: "Keep the top N stocks each day",
} as const;

/** The confirmation after a save: the name it was saved under and where to find it again. */
export function savedScreenNotice(name: string): string {
  return `Saved “${name}”. Find it again under Actions → Load screen → Saved.`;
}
