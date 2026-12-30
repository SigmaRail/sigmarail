/**
 * What the Accounts page needs (issue 1654), as the server's stored accounts fill it (issue 1659).
 * A figure the account's source does not give is null, never 0. Nothing here knows of a deployment:
 * a deployed strategy's figures come from its own records, on the Dashboard.
 */

import { performanceOf, type ValuePoint } from "./performance";

/** One holding of an account. Two holdings may have the same symbol. */
export type AccountHolding = {
  /** Null when the account's source names none. */
  symbol: string | null;
  /** Its value at the price `price_source` names, below 0 for a short position; null when it can't be priced. */
  value: number | null;
  /** Which price valued it: `closeunadj`, the stored unadjusted close, or `brokerage`, the brokerage's own price; null with no value. */
  price_source: string | null;
  /** The session of that close, or the New York date of the brokerage's snapshot; null with no value. */
  price_date: string | null;
  /** The stock's return on `price_date`; null unless `price_source` is `closeunadj`, and when a close is not stored. */
  ret_1d: number | null;
  /** The session it was bought; null when the account does not say. */
  bought_on: string | null;
  /** What was paid for it; null when the account does not say. */
  cost: number | null;
  /** SPY's close on the session it was bought; null without that session. */
  spy_close_at_buy: number | null;
  /** A year of dividends at its current rate, in the account's money; null when it is not known. */
  yearly_dividends: number | null;
};

/** An account's value on one session, with whether the account's own records support it. */
export type AccountSession = {
  date: string;
  /** The whole account's value at the session's close, as the brokerage reports it. */
  total_equity: number;
  /** Deposits minus withdrawals since the session before; null when they are not known. */
  net_deposits: number | null;
  /** SPY's close on the same session; null when it is not stored. */
  spy_close: number | null;
  /** False when the stored value does not agree with the value rebuilt from the account's holdings and activities: no return is worked out across it. */
  supported: boolean;
};

/** An account's sessions as the points a return is worked out from. */
export const valuePoints = (sessions: AccountSession[]): ValuePoint[] =>
  sessions.map((point) => ({ date: point.date, value: point.total_equity, net_deposits: point.net_deposits, spy_close: point.spy_close }));

export type Account = {
  account_id: string;
  name: string;
  /** The brokerage's name as the account's source gives it; null for a paper account or when it is not known. */
  institution_name: string | null;
  /** A paper account holds no real money and is never in a total. */
  paper: boolean;
  /** The whole account's value per session, with its deposits minus withdrawals. */
  sessions: AccountSession[];
  /** Cash not in any holding; null when it is not known. */
  cash_outside_holdings: number | null;
  /** Every holding. With the cash they add up to the account. */
  holdings: AccountHolding[];
};

/** A holding's figures as a row reads them. A figure that depends on a missing fact is null. */
export type HoldingFacts = {
  /** Its place among the account's holdings: two holdings may have the same symbol, or none. */
  key: string;
  symbol: string | null;
  value: number | null;
  /** Its share of the account's value. */
  share: number | null;
  today: number | null;
  bought_on: string | null;
  /** Its gain since it was bought. */
  gain: number | null;
  /** SPY since the session it was bought. */
  spy: number | null;
};

export function holdingFacts(account: Account): HoldingFacts[] {
  const last = account.sessions[account.sessions.length - 1];
  return account.holdings.map((holding, index) => ({
    key: String(index),
    symbol: holding.symbol,
    value: holding.value,
    share: holding.value !== null && last && last.total_equity > 0 ? holding.value / last.total_equity : null,
    today: holding.ret_1d,
    bought_on: holding.bought_on,
    // Over what was paid or, for a short position, received: a short that fell in value is a gain.
    gain: holding.value !== null && holding.cost !== null && holding.cost !== 0 ? (holding.value - holding.cost) / Math.abs(holding.cost) : null,
    spy:
      holding.bought_on !== null && holding.spy_close_at_buy !== null && holding.spy_close_at_buy > 0 && last && last.spy_close !== null
        ? last.spy_close / holding.spy_close_at_buy - 1
        : null,
  }));
}

/**
 * The sessions a return may be worked out over: the unbroken supported run that ends at the latest
 * session. Empty when the latest session is not supported.
 */
export function supportedRun(sessions: AccountSession[]): AccountSession[] {
  let start = sessions.length;
  while (start > 0 && sessions[start - 1].supported) start -= 1;
  return sessions.slice(start);
}

/** The accounts whose money is real: the only ones a share is of. */
export const realAccounts = (accounts: Account[]): Account[] => accounts.filter((account) => !account.paper);

/** One row's figures in the accounts table. A figure that depends on a missing fact is null, never 0. */
export type AccountFigures = {
  /** Positions plus cash at the latest close. */
  total: number | null;
  /** How many different stocks and funds are held. */
  holdings: number;
  /** The value of all positions, long plus short, as a share of the total; null when any position's value is unknown. */
  invested: number | null;
  today: number | null;
  /** A year of dividends at each holding's current rate, as a share of the total; null when any holding's is unknown. */
  yield: number | null;
  since_start: number | null;
  spy: number | null;
  /** The date of the latest session the figures are from; null with no session. */
  last_session: string | null;
  /** The session the return starts from, when earlier sessions are left out of it; null when none is, or no return can start. */
  return_from: string | null;
};

/** The figures of an account. */
export function accountFigures(account: Account): AccountFigures {
  const { sessions, holdings: held } = account;
  // Returns keep to the sessions the account's records support.
  const run = supportedRun(sessions);
  const performance = performanceOf(valuePoints(run));
  const total = sessions.length > 0 ? sessions[sessions.length - 1].total_equity : null;
  const whole = total !== null && total > 0 ? total : null;
  const dividends = held.reduce<number | null>((sum, holding) => (sum === null || holding.yearly_dividends === null ? null : sum + holding.yearly_dividends), 0);
  const positions = held.reduce<number | null>((sum, holding) => (sum === null || holding.value === null ? null : sum + Math.abs(holding.value)), 0);
  const named = held.filter((holding) => holding.symbol !== null);
  return {
    total,
    // A holding with no symbol is counted by itself: nothing says it is the same as another.
    holdings: new Set(named.map((holding) => holding.symbol)).size + (held.length - named.length),
    invested: whole === null || positions === null ? null : positions / whole,
    today: performance.today,
    yield: whole === null || dividends === null ? null : dividends / whole,
    since_start: performance.since_start,
    spy: performance.spy_since_start,
    last_session: sessions.length > 0 ? sessions[sessions.length - 1].date : null,
    return_from: run.length > 0 && run.length < sessions.length ? run[0].date : null,
  };
}

export const ACCOUNT_SORTS = ["name", "total", "holdings", "invested", "today", "yield", "since_start", "spy"] as const;
export type AccountSortField = (typeof ACCOUNT_SORTS)[number];
export type AccountSort = { field: AccountSortField; direction: "asc" | "desc" };
/** The table opens with the largest account first. */
export const FIRST_SORT: AccountSort = { field: "total", direction: "desc" };

function sortValue(account: Account, field: AccountSortField): number | string | null {
  if (field === "name") return account.name.toLowerCase();
  return accountFigures(account)[field];
}

/**
 * The accounts in the order the table shows them: pinned accounts first, then by the chosen
 * column. An unknown figure is last in both directions.
 */
export function sortAccounts(accounts: Account[], sort: AccountSort, pinned: readonly string[] = []): Account[] {
  const sign = sort.direction === "asc" ? 1 : -1;
  const keyed = accounts.map((account, index) => ({ account, index, key: sortValue(account, sort.field), pin: pinned.includes(account.account_id) }));
  keyed.sort((a, b) => {
    if (a.pin !== b.pin) return a.pin ? -1 : 1;
    if (a.key === null || b.key === null) return a.key === b.key ? a.index - b.index : a.key === null ? 1 : -1;
    if (a.key === b.key) return a.index - b.index;
    return (a.key < b.key ? -1 : 1) * sign;
  });
  return keyed.map((entry) => entry.account);
}

/** What the broker column and filter call an account's broker; null when a real account's is not known. */
export const brokerOf = (account: Account): string | null => (account.paper ? "Paper" : account.institution_name);

/** Every broker the filter offers, by name, with "Paper" last when a paper account exists. */
export function brokersOf(accounts: Account[]): string[] {
  const names = [...new Set(accounts.filter((account) => !account.paper && account.institution_name !== null).map((account) => account.institution_name!))].sort();
  return accounts.some((account) => account.paper) ? [...names, "Paper"] : names;
}

/** Whether a search by name or by a symbol held, and a broker choice, keep the account. An empty one keeps all. */
export function accountMatches(account: Account, search: string, broker: string): boolean {
  if (broker && brokerOf(account) !== broker) return false;
  const words = search.trim().toLowerCase();
  if (!words) return true;
  return account.name.toLowerCase().includes(words) || account.holdings.some((holding) => holding.symbol?.toLowerCase() === words);
}
