import type { PanelKey } from "./types";

/** The panels that start closed below the wide form. */
export const CLOSING_PANELS = ["financialStrength", "growth", "ownership"] as const satisfies readonly PanelKey[];
export type ClosingPanel = (typeof CLOSING_PANELS)[number];

export const OPEN_PANELS_KEY = "sigmarail-studio.stock-page.open-panels.v1";

/** What this browser last left open; nothing when it never did or can't say. */
export function loadOpenPanels(): ClosingPanel[] {
  try {
    const saved: unknown = JSON.parse(window.localStorage.getItem(OPEN_PANELS_KEY) ?? "[]");
    return Array.isArray(saved) ? CLOSING_PANELS.filter((key) => saved.includes(key)) : [];
  } catch {
    return [];
  }
}

export function saveOpenPanels(open: ClosingPanel[]): void {
  try {
    window.localStorage.setItem(OPEN_PANELS_KEY, JSON.stringify(open));
  } catch {
    // The panels still open for this view.
  }
}
