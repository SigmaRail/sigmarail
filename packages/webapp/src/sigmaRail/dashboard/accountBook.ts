/**
 * What the Dashboard needs for the accounts (issue 1654), as the server's stored accounts fill it
 * (issue 1659). A figure the account's source does not give is null, never 0.
 *
 * An account's value counts once. A part's value is a share of its account's, never added to it.
 */

import { performanceOf, type ValuePoint } from "./performance";

/** One share of an account: what one deployment bought, or everything no deployment bought. */
export type AccountPart = {
  kind: "deployment" | "by_hand";
  /** Null for the part held by hand. */
  deployment_id: string | null;
  strategy: string | null;
  /** The deployment's state in served words; null for the part held by hand. */
  state: string | null;
  alerts_needing_person: number | null;
  /** The part's value per session; deposits and withdrawals that reached this part. */
  sessions: ValuePoint[];
};

/** One holding of an account. The same symbol held by a deployment and by hand is two holdings. */
export type AccountHolding = {
  /** Null when the account's source names none. */
  symbol: string | null;
  /** Its value at the latest stored close, below 0 for a short position; null when it can't be priced. */
  value: number | null;
  /** The stock's return on the latest session; null when it is not stored. */
  today: number | null;
  /** The session it was bought; null when the account does not say. */
  bought_on: string | null;
  /** What was paid for it; null when the account does not say. */
  cost: number | null;
  /** SPY's close on the session it was bought; null without that session. */
  spy_close_at_buy: number | null;
  /** The deployment that bought it; null when it is held by hand. */
  deployment_id: string | null;
  /** A year of dividends at its current rate, in the account's money; null when it is not known. */
  yearly_dividends: number | null;
};

/** An account's value on one session, with whether the account's own records support it. */
export type AccountSession = ValuePoint & {
  /** False when the stored value does not agree with the value rebuilt from the account's holdings and activities: no return is worked out across it. */
  supported: boolean;
};

export type Account = {
  account_id: string;
  name: string;
  /** The brokerage's name as the account's source gives it; null for a paper account or when it is not known. */
  broker: string | null;
  /** A paper account holds no real money and is never in a total. */
  paper: boolean;
  /** The whole account's value per session, with its deposits minus withdrawals. */
  sessions: AccountSession[];
  /** Its running deployments, and one part for what no deployment bought; empty while no deployment runs in it. They add up to the account. */
  parts: AccountPart[];
  /** Cash not in any holding; null when it is not known. */
  cash: number | null;
  /** Every holding, with or without a deployment on it. With the cash they add up to the account. */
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
  /** The deployment's strategy; null when it is held by hand. */
  held_by: string | null;
  /** The deployment that holds it; null when it is held by hand. */
  deployment_id: string | null;
};

export function holdingFacts(account: Account, byHandOnly = false): HoldingFacts[] {
  const last = account.sessions[account.sessions.length - 1];
  return account.holdings
    .map((holding, index) => ({ holding, key: String(index) }))
    .filter(({ holding }) => !byHandOnly || holding.deployment_id === null)
    .map(({ holding, key }) => ({
      key,
      symbol: holding.symbol,
      value: holding.value,
      share: holding.value !== null && last && last.value > 0 ? holding.value / last.value : null,
      today: holding.today,
      bought_on: holding.bought_on,
      // Over what was paid or, for a short position, received: a short that fell in value is a gain.
      gain: holding.value !== null && holding.cost !== null && holding.cost !== 0 ? (holding.value - holding.cost) / Math.abs(holding.cost) : null,
      spy:
        holding.bought_on !== null && holding.spy_close_at_buy !== null && holding.spy_close_at_buy > 0 && last && last.spy_close !== null
          ? last.spy_close / holding.spy_close_at_buy - 1
          : null,
      held_by: holding.deployment_id === null ? null : account.parts.find((part) => part.deployment_id === holding.deployment_id)?.strategy ?? null,
      deployment_id: holding.deployment_id,
    }));
}

/**
 * The accounts' value and deposits added, on every session any of them has. An account counts
 * from its first session: its value on that day is money coming in, never a gain. On a later
 * session it has no value for, it counts at its latest stored value, with no change and no
 * deposit of its own; `olderValuesIn` says how old such values are, and the page shows it.
 * Deposits that are not known for one account are not known for the total. An account with no
 * session is in no total; `notCountedIn` counts those, and the page says how many.
 */
export function totalOf(accounts: Account[]): ValuePoint[] {
  const byDate = accounts.map((account) => new Map(account.sessions.map((point) => [point.date, point])));
  const dates = [...new Set(accounts.flatMap((account) => account.sessions.map((point) => point.date)))].sort();
  const latest: Array<number | null> = accounts.map(() => null);
  return dates.map((date) => {
    let flows: number | null = 0;
    let spy: number | null = null;
    byDate.forEach((sessions, index) => {
      const point = sessions.get(date);
      if (!point) return;
      // Joining: the whole value arrives; the deposits stored for a first session are not needed.
      const added = latest[index] === null ? point.value : point.net_deposits;
      flows = flows === null || added === null ? null : flows + added;
      latest[index] = point.value;
      spy = spy ?? point.spy_close;
    });
    return { date, value: latest.reduce<number>((sum, value) => sum + (value ?? 0), 0), net_deposits: flows, spy_close: spy };
  });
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

/** Whether the account's return starts after its first session: its latest session is supported and an earlier one is not. */
export function leavesOutValues(account: Account): boolean {
  const run = supportedRun(account.sessions);
  return run.length > 0 && run.length < account.sessions.length;
}

/** Whether the account's latest session is not supported, so that it has no return at all. */
export const latestUnconfirmed = (account: Account): boolean => account.sessions.length > 0 && !account.sessions[account.sessions.length - 1].supported;

/**
 * The first session from which every account with a value is supported up to its latest session,
 * so a return of the total never crosses an unsupported value and no account joins inside it.
 * Null when an account's latest session is not supported, or none has a session. An account that
 * has never held anything adds nothing on any session, so it does not move the date.
 */
export function totalReturnFrom(accounts: Account[]): string | null {
  let from: string | null = null;
  for (const account of accounts) {
    if (account.sessions.length === 0) continue;
    const run = supportedRun(account.sessions);
    if (run.length === 0) return null;
    if (account.sessions.every((point) => point.value === 0)) continue;
    if (from === null || run[0].date > from) from = run[0].date;
  }
  return from ?? accounts.flatMap((account) => account.sessions.slice(0, 1).map((point) => point.date)).sort()[0] ?? null;
}

/** The accounts counted in a total at a value older than the total's latest session, out of all of them. */
export type OlderValues = { accounts: number; of: number; oldest: string };

/** How many of the accounts have no session, so no value a total could count. */
export const notCountedIn = (accounts: Account[]): number => accounts.filter((account) => account.sessions.length === 0).length;

/** Null when every account with a session has one on the latest session of them all. */
export function olderValuesIn(accounts: Account[]): OlderValues | null {
  const newest = accounts.flatMap((account) => (account.sessions.length > 0 ? [account.sessions[account.sessions.length - 1].date] : []));
  if (newest.length === 0) return null;
  const last = newest.reduce((a, b) => (a > b ? a : b));
  const older = newest.filter((date) => date < last);
  return older.length === 0 ? null : { accounts: older.length, of: accounts.length, oldest: older.reduce((a, b) => (a < b ? a : b)) };
}

/** The accounts whose money is real: the only ones a total may add. */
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

/** The figures of an account, or of one part of it when `part` is given. */
export function accountFigures(account: Account, part?: AccountPart): AccountFigures {
  const sessions = part ? part.sessions : account.sessions;
  const held = part ? account.holdings.filter((holding) => holding.deployment_id === part.deployment_id) : account.holdings;
  // A part's values are the runner's own. An account's returns keep to the sessions its records support.
  const run = part ? part.sessions : supportedRun(account.sessions);
  const performance = performanceOf(run);
  const total = sessions.length > 0 ? sessions[sessions.length - 1].value : null;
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

/** How many deployments are running in the account. */
export const deploymentsIn = (account: Account): number => account.parts.filter((part) => part.kind === "deployment").length;

export const ACCOUNT_SORTS = ["name", "total", "holdings", "invested", "today", "yield", "since_start", "spy", "deployments"] as const;
export type AccountSortField = (typeof ACCOUNT_SORTS)[number];
export type AccountSort = { field: AccountSortField; direction: "asc" | "desc" };
/** The table opens with the largest account first. */
export const FIRST_SORT: AccountSort = { field: "total", direction: "desc" };

function sortValue(account: Account, field: AccountSortField): number | string | null {
  if (field === "name") return account.name.toLowerCase();
  if (field === "deployments") return deploymentsIn(account);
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
export const brokerOf = (account: Account): string | null => (account.paper ? "Paper" : account.broker);

/** Every broker the filter offers, by name, with "Paper" last when a paper account exists. */
export function brokersOf(accounts: Account[]): string[] {
  const names = [...new Set(accounts.filter((account) => !account.paper && account.broker !== null).map((account) => account.broker!))].sort();
  return accounts.some((account) => account.paper) ? [...names, "Paper"] : names;
}

/** Whether a search by name or by a symbol held, and a broker choice, keep the account. An empty one keeps all. */
export function accountMatches(account: Account, search: string, broker: string): boolean {
  if (broker && brokerOf(account) !== broker) return false;
  const words = search.trim().toLowerCase();
  if (!words) return true;
  return account.name.toLowerCase().includes(words) || account.holdings.some((holding) => holding.symbol?.toLowerCase() === words);
}
