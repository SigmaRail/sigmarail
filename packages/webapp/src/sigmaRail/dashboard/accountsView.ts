/**
 * How the accounts table is arranged (issue 1654). The sort and the pinned accounts are kept in
 * this browser, like Private. The search and the broker choice last while Studio is open, so
 * coming back from an opened account finds them as they were; they are never put in an address.
 */
import { useSyncExternalStore } from "react";
import { ACCOUNT_SORTS, FIRST_SORT, type AccountSort } from "./accountBook";

const KEY = "sigmarail.accounts.view";

export type AccountsView = { sort: AccountSort; pinned: string[]; search: string; broker: string };

function read(): AccountsView {
  const fresh: AccountsView = { sort: FIRST_SORT, pinned: [], search: "", broker: "" };
  try {
    const stored = JSON.parse(window.localStorage.getItem(KEY) ?? "null") as { sort?: AccountSort; pinned?: unknown } | null;
    if (!stored) return fresh;
    const sort = stored.sort && ACCOUNT_SORTS.includes(stored.sort.field) && (stored.sort.direction === "asc" || stored.sort.direction === "desc") ? stored.sort : FIRST_SORT;
    const pinned = Array.isArray(stored.pinned) ? stored.pinned.filter((id): id is string => typeof id === "string") : [];
    return { ...fresh, sort, pinned };
  } catch {
    return fresh;
  }
}

let view = read();
const listeners = new Set<() => void>();

export const accountsView = (): AccountsView => view;

export function setAccountsView(change: Partial<AccountsView>): void {
  view = { ...view, ...change };
  try {
    window.localStorage.setItem(KEY, JSON.stringify({ sort: view.sort, pinned: view.pinned }));
  } catch {
    // A full or blocked store only forgets the arrangement at the next load.
  }
  listeners.forEach((listener) => listener());
}

/** Reads the stored arrangement again: for a test that starts from a browser's stored state. */
export function reloadAccountsView(): void {
  view = read();
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useAccountsView(): AccountsView {
  return useSyncExternalStore(subscribe, accountsView, accountsView);
}

/** A header pressed: the first press sorts largest first (names A to Z); a second reverses it. */
export function nextSort(current: AccountSort, field: AccountSort["field"]): AccountSort {
  if (current.field === field) return { field, direction: current.direction === "asc" ? "desc" : "asc" };
  return { field, direction: field === "name" ? "asc" : "desc" };
}

/** What a row opens: an account's holdings, the ones held by hand, or a deployment. */
export type Opened = { kind: "deployment"; id: string } | { kind: "account"; id: string; byHand: boolean };

/** One name per opened view, so the page can put the focus back on the row that opened it. */
export const keyOf = (opened: Opened) => (opened.kind === "account" ? `account:${opened.id}${opened.byHand ? ":by-hand" : ""}` : `deployment:${opened.id}`);
