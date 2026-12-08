/** Starting height of a chart that keeps its own height (``heightStorageKey``). */
export const INLINE_CHART_HEIGHT = 460;

/**
 * The height a chart with its own ``heightStorageKey`` opens at: the saved one, else the default.
 * A loading chart can hold the same space, so what sits below it doesn't move (#548).
 */
export function ownChartHeight(heightStorageKey: string): number {
  try {
    const saved = Number(window.localStorage.getItem(heightStorageKey));
    return Number.isFinite(saved) && saved >= 320 ? Math.min(850, Math.round(saved)) : INLINE_CHART_HEIGHT;
  } catch {
    return INLINE_CHART_HEIGHT;
  }
}
