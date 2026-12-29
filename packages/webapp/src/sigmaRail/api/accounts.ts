/**
 * The stored brokerage accounts (issue 1659), in the shape the Dashboard reads. Nothing here is
 * worked out in the browser: a figure the server does not give stays null.
 */
import type { Account } from "../dashboard/accountBook";
import { sigmarailGraphql } from "./paperDeployments";

export type StoredAccounts = {
  /** The server's sentence when this person may not see the accounts; null when they may. */
  refusal: string | null;
  /** When the accounts were last synced from the brokerage connection; null when it is not known. */
  synced_at: string | null;
  /** The session whose stored closes value the holdings; null when none is stored. */
  priced_on: string | null;
  accounts: Account[];
};

const ACCOUNTS_QUERY = `
  query SigmaRailAccounts($tenantId: ID!) {
    sigmarailAccounts(tenantId: $tenantId) {
      refusal
      syncedAt
      pricedOn
      accounts {
        accountId
        name
        broker
        paper
        cash
        sessions { date value netDeposits spyClose supported }
        holdings { symbol value today cost boughtOn spyCloseAtBuy yearlyDividends deploymentId }
      }
    }
  }
`;

type Served = {
  refusal?: string | null;
  syncedAt?: string | null;
  pricedOn?: string | null;
  accounts?: Array<{
    accountId: string;
    name: string;
    broker: string | null;
    paper: boolean;
    cash: number | null;
    sessions: Array<{ date: string; value: number; netDeposits: number | null; spyClose: number | null; supported: boolean }>;
    holdings: Array<{
      symbol: string | null;
      value: number | null;
      today: number | null;
      cost: number | null;
      boughtOn: string | null;
      spyCloseAtBuy: number | null;
      yearlyDividends: number | null;
      deploymentId: string | null;
    }>;
  }> | null;
};

export async function fetchAccounts(): Promise<StoredAccounts> {
  const served = (await sigmarailGraphql(ACCOUNTS_QUERY, {}, "sigmarailAccounts")) as Served | null | undefined;
  if (!served) throw new Error("The accounts were not returned");
  return {
    refusal: served.refusal ?? null,
    synced_at: served.syncedAt ?? null,
    priced_on: served.pricedOn ?? null,
    accounts: (served.accounts ?? []).map((account) => ({
      account_id: account.accountId,
      name: account.name,
      broker: account.broker ?? null,
      paper: account.paper,
      cash: account.cash ?? null,
      sessions: account.sessions.map((point) => ({ date: point.date, value: point.value, net_deposits: point.netDeposits ?? null, spy_close: point.spyClose ?? null, supported: point.supported })),
      // No stored account is linked to a deployment, so none has a part of its own.
      parts: [],
      holdings: account.holdings.map((holding) => ({
        symbol: holding.symbol ?? null,
        value: holding.value ?? null,
        today: holding.today ?? null,
        cost: holding.cost ?? null,
        bought_on: holding.boughtOn ?? null,
        spy_close_at_buy: holding.spyCloseAtBuy ?? null,
        yearly_dividends: holding.yearlyDividends ?? null,
        deployment_id: holding.deploymentId ?? null,
      })),
    })),
  };
}
