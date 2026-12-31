/**
 * Unsaved version 3 edits kept in the browser, so a reload or a sign-in does not lose them
 * (issue #419). One draft per strategy id; a strategy that has never been saved uses `new`.
 *
 * A draft stores the local document and the saved document it was edited from. Restoring it
 * merges those edits into whatever the server holds now with the same item-by-item merge
 * used for saves made elsewhere (ADR 0026), so a draft never silently overwrites a newer save.
 */
import type { V3Document } from "./v3Document";
import { canonical } from "./v3Merge";

const PREFIX = "sigmarail.strategy-draft.v1:";

export type V3Draft = {
  /** The local edits, in save form. */
  doc: V3Document;
  /** The saved document the edits started from, in save form; null for a never-saved strategy. */
  base: V3Document | null;
  /** The content hash of `base`. */
  baseHash: string | null;
  /** When the draft was last written (ISO time). */
  savedAt: string;
  /** The browser tab that wrote it (issue #476); absent from drafts kept before tabs were told apart. */
  tab?: string;
};

/** A never-saved draft to open in the editor; `savedAt` is null when the browser couldn't store it. */
export type KeptDraft = { doc: V3Document; savedAt: string | null; /** The button that asked is gone. */ focusName?: boolean };

/** This tab's id: drafts it writes carry it, so another tab's edits can be told from its own. */
export const TAB_ID: string =
  typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `tab-${Math.random().toString(36).slice(2)}-${Date.now().toString(36)}`;

export function draftKey(irId: string | null | undefined): string {
  return `${PREFIX}${irId || "new"}`;
}

function storage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

export function readDraft(irId: string | null | undefined): V3Draft | null {
  return parseDraft(storage()?.getItem(draftKey(irId)) ?? null);
}

/** Enough of a version 3 document's shape to compare it item by item without throwing. */
function looksLikeDocument(value: unknown): boolean {
  if (!value || typeof value !== "object") return false;
  const doc = value as Record<string, unknown>;
  const isObject = (v: unknown) => Boolean(v) && typeof v === "object";
  return (
    ["params", "defs", "universe", "alpha", "portfolio", "risk", "execution"].every((k) => isObject(doc[k])) &&
    isObject((doc.portfolio as Record<string, unknown>).allocation)
  );
}

/** A stored draft from its raw text, as read from storage or a `storage` event; null if unreadable. */
export function parseDraft(raw: string | null): V3Draft | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as V3Draft;
    if (!parsed || typeof parsed !== "object" || typeof parsed.savedAt !== "string") return null;
    if (!looksLikeDocument(parsed.doc) || (parsed.base != null && !looksLikeDocument(parsed.base))) return null;
    return parsed;
  } catch {
    return null;
  }
}

/**
 * The never-saved draft to offer: `held`, the one this tab couldn't store, or the stored one.
 * The held one is this tab's newest work, so it wins over an older stored draft and over another
 * tab's. It loses only to a draft this tab stored after it, which makes it out of date.
 */
export function neverSavedDraftInHand(held: KeptDraft | null): KeptDraft | null {
  const stored = readDraft(null);
  if (!held) return stored;
  const storedSince = stored?.tab === TAB_ID && held.savedAt !== null && stored.savedAt > held.savedAt;
  return storedSince ? stored : held;
}

export function writeDraft(irId: string | null | undefined, draft: V3Draft): void {
  try {
    storage()?.setItem(draftKey(irId), JSON.stringify({ ...draft, tab: TAB_ID }));
  } catch {
    // Storage full or blocked: the draft simply isn't kept.
  }
}

/**
 * Clear the stored draft unless another tab wrote it (issue #476): that tab's unsaved edits stay
 * stored until it saves or discards them.
 */
export function clearOwnDraft(irId: string | null | undefined): void {
  const stored = readDraft(irId);
  if (!stored?.tab || stored.tab === TAB_ID) clearDraft(irId);
}

/**
 * Whether this tab may replace or remove the stored never-saved draft (#1366). The browser keeps
 * one, and it belongs to the tab that wrote it: another tab's is a different strategy. `agreed` are
 * drafts, as `canonical` text, that this tab restored or the person agreed to discard; one still
 * stored exactly like that is this tab's too, which an earlier load of this page needs after a reload.
 */
export function ownsNewDraft(...agreed: (string | null)[]): boolean {
  const stored = readDraft(null);
  return !stored || stored.tab === TAB_ID || agreed.includes(canonical(stored.doc));
}

/** Clear the never-saved draft, unless it is another tab's (see `ownsNewDraft`). */
export function clearNewDraft(...agreed: (string | null)[]): void {
  if (ownsNewDraft(...agreed)) clearDraft(null);
}

export function clearDraft(irId: string | null | undefined): void {
  try {
    storage()?.removeItem(draftKey(irId));
  } catch {
    // Nothing to clear.
  }
}
