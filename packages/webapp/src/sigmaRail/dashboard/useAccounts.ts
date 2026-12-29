/**
 * The person's accounts (issue 1654). No service returns them yet, so this gives the example
 * accounts and says so; the layout reads only this shape, so a later service changes this file alone.
 */
import type { Account } from "./accountBook";
import { EXAMPLE_ACCOUNTS } from "./exampleDeployment";

export type AccountsRead = {
  accounts: Account[];
  /** True while the accounts are examples: every part that shows them carries the example label. */
  example: boolean;
  failed: boolean;
  retry: () => void;
};

const EXAMPLE: AccountsRead = { accounts: EXAMPLE_ACCOUNTS, example: true, failed: false, retry: () => undefined };

export function useAccounts(): AccountsRead {
  return EXAMPLE;
}
