/**
 * The person's stored accounts (issue 1659), read once for the Dashboard and the Accounts page.
 * The layout reads only this shape. It is never filled with examples: while loading, after a
 * failed read, after a refusal and with no account stored it says which, with no account.
 */
import { useQuery } from "@tanstack/react-query";
import { fetchAccounts } from "../api/accounts";
import type { Account } from "./accountBook";

export type AccountsRead = {
  /** `ready` with no account means none is stored. */
  state: "loading" | "failed" | "refused" | "ready";
  /** Empty in every state but `ready`. */
  accounts: Account[];
  /** The server's sentence when `refused`. */
  refusal: string | null;
  /** When the accounts were last synced; null when it is not known. */
  snapshot_at: string | null;
  /** The session whose stored closes value the holdings; null when none is stored. */
  priced_on: string | null;
  retry: () => void;
};

const NONE: Account[] = [];

export function useAccounts(): AccountsRead {
  const query = useQuery({ queryKey: ["sigmarail-accounts"], queryFn: fetchAccounts, staleTime: 60_000 });
  const retry = () => void query.refetch();
  const blank = { accounts: NONE, refusal: null, snapshot_at: null, priced_on: null, retry };
  // A failed refetch keeps what was read before; only a first read that fails has nothing to show.
  if (!query.data) return { ...blank, state: query.isError ? "failed" : "loading" };
  if (query.data.refusal !== null) return { ...blank, state: "refused", refusal: query.data.refusal };
  return { state: "ready", accounts: query.data.accounts, refusal: null, snapshot_at: query.data.snapshot_at, priced_on: query.data.priced_on, retry };
}
