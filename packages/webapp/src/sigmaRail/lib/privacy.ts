/**
 * Private (issue 1654): one choice, kept in this browser, that takes the person's own money
 * amounts and share counts out of the page. A stock's price is public and is not hidden.
 *
 * Every amount of the person's own is written with `ownMoney`, and every share count with
 * `ownShares`, so a new cell is private without knowing the setting. The choice is read when
 * this module loads, before anything is drawn, so an amount never shows first.
 */
import { useSyncExternalStore } from "react";
import { formatMoney, formatNumber, MISSING, type NumberOptions } from "./format";

const KEY = "sigmarail.dashboard.private";
/** What stands where an amount is hidden and no percentage can take its place. */
export const HIDDEN = "Hidden";

function read(): boolean {
  try {
    return window.localStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

let hidden = read();
const listeners = new Set<() => void>();

export function isPrivate(): boolean {
  return hidden;
}

export function setPrivate(next: boolean): void {
  hidden = next;
  try {
    if (next) window.localStorage.setItem(KEY, "1");
    else window.localStorage.removeItem(KEY);
  } catch {
    // A full or blocked store only forgets the choice at the next load.
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The choice, for a component that draws amounts: it draws again when the choice changes. */
export function usePrivate(): boolean {
  return useSyncExternalStore(subscribe, isPrivate, isPrivate);
}

const masked = (text: string) => (hidden && text !== MISSING ? HIDDEN : text);

/** An amount of the person's own money. */
export function ownMoney(value: number | null | undefined, options?: NumberOptions): string {
  return masked(formatMoney(value, options));
}

/** A number of shares the person holds or orders: with a price it gives the amount away. */
export function ownShares(value: number | null | undefined, options?: NumberOptions): string {
  return masked(formatNumber(value, options));
}

/** A served sentence, with any dollar amount and share count in it taken out. */
export function ownText(text: string): string {
  if (!hidden) return text;
  return text
    .replace(/\b\d[\d,]*(\.\d+)? shares?\b/g, "a hidden number of shares")
    .replace(/[−+-]?\$\s?\d[\d,]*(\.\d+)?/g, "a hidden amount");
}
