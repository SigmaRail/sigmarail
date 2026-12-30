/**
 * The stored brokerage accounts (issue 1659), in the shape the Accounts page reads. Nothing here is
 * worked out in the browser: a figure the server does not give stays null.
 */
import type { Account } from "../dashboard/accountBook";
import { sigmarailGraphql } from "./paperDeployments";

export type StoredAccounts = {
  /** The server's sentence when this person may not see the accounts; null when they may. */
  refusal: string | null;
  /** When the accounts were last synced from the brokerage connection; null when it is not known. */
  snapshot_at: string | null;
  /** The session whose stored closes value the holdings; null when none is stored. */
  priced_on: string | null;
  accounts: Account[];
};

const ACCOUNTS_QUERY = `
  query SigmaRailAccounts($tenantId: ID!) {
    sigmarailAccounts(tenantId: $tenantId) {
      refusal
      snapshotAt
      pricedOn
      accounts {
        accountId
        name
        institutionName
        paper
        cashOutsideHoldings
        sessions { date totalEquity netDeposits spyClose supported }
        holdings { symbol value priceSource priceDate ret1d cost boughtOn spyCloseAtBuy yearlyDividends }
      }
    }
  }
`;

type Served = {
  refusal?: string | null;
  snapshotAt?: string | null;
  pricedOn?: string | null;
  accounts?: Array<{
    accountId: string;
    name: string;
    institutionName: string | null;
    paper: boolean;
    cashOutsideHoldings: number | null;
    sessions: Array<{ date: string; totalEquity: number; netDeposits: number | null; spyClose: number | null; supported: boolean }>;
    holdings: Array<{
      symbol: string | null;
      value: number | null;
      priceSource: string | null;
      priceDate: string | null;
      ret1d: number | null;
      cost: number | null;
      boughtOn: string | null;
      spyCloseAtBuy: number | null;
      yearlyDividends: number | null;
    }>;
  }> | null;
};

export async function fetchAccounts(): Promise<StoredAccounts> {
  const served = (await sigmarailGraphql(ACCOUNTS_QUERY, {}, "sigmarailAccounts")) as Served | null | undefined;
  if (!served) throw new Error("The accounts were not returned");
  return {
    refusal: served.refusal ?? null,
    snapshot_at: served.snapshotAt ?? null,
    priced_on: served.pricedOn ?? null,
    accounts: (served.accounts ?? []).map((account) => ({
      account_id: account.accountId,
      name: account.name,
      institution_name: account.institutionName ?? null,
      paper: account.paper,
      cash_outside_holdings: account.cashOutsideHoldings ?? null,
      sessions: account.sessions.map((point) => ({ date: point.date, total_equity: point.totalEquity, net_deposits: point.netDeposits ?? null, spy_close: point.spyClose ?? null, supported: point.supported })),
      holdings: account.holdings.map((holding) => ({
        symbol: holding.symbol ?? null,
        value: holding.value ?? null,
        price_source: holding.priceSource ?? null,
        price_date: holding.priceDate ?? null,
        ret_1d: holding.ret1d ?? null,
        cost: holding.cost ?? null,
        bought_on: holding.boughtOn ?? null,
        spy_close_at_buy: holding.spyCloseAtBuy ?? null,
        yearly_dividends: holding.yearlyDividends ?? null,
      })),
    })),
  };
}
