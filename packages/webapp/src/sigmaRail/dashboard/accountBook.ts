/**
 * What the Dashboard needs for the accounts, which no service returns yet (issue 1654). The names
 * are the shape a later backend change serves; until then only the example module fills it.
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
  symbol: string;
  /** Its value at the latest close. */
  value: number;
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

export type Account = {
  account_id: string;
  name: string;
  /** The brokerage's name as the account's source gives it; null for a paper account or when it is not known. */
  broker: string | null;
  /** A paper account holds no real money and is never in a total. */
  paper: boolean;
  /** The whole account's value per session, with its deposits minus withdrawals. */
  sessions: ValuePoint[];
  /** Its running deployments, and one part for what no deployment bought. They add up to the account. */
  parts: AccountPart[];
  /** Cash not in any holding; null when it is not known. */
  cash: number | null;
  /** Every holding, with or without a deployment on it. With the cash they add up to the account. */
  holdings: AccountHolding[];
};

/** A holding's figures as a row reads them. A figure that depends on a missing fact is null. */
export type HoldingFacts = {
  symbol: string;
  value: number;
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
    .filter((holding) => !byHandOnly || holding.deployment_id === null)
    .map((holding) => ({
      symbol: holding.symbol,
      value: holding.value,
      share: last && last.value > 0 ? holding.value / last.value : null,
      today: holding.today,
      bought_on: holding.bought_on,
      gain: holding.cost !== null && holding.cost > 0 ? holding.value / holding.cost - 1 : null,
      spy:
        holding.bought_on !== null && holding.spy_close_at_buy !== null && holding.spy_close_at_buy > 0 && last && last.spy_close !== null
          ? last.spy_close / holding.spy_close_at_buy - 1
          : null,
      held_by: holding.deployment_id === null ? null : account.parts.find((part) => part.deployment_id === holding.deployment_id)?.strategy ?? null,
      deployment_id: holding.deployment_id,
    }));
}

/**
 * The accounts' value and deposits added per session; a session any account lacks is left out.
 * A deposit or withdrawal on a session left out is counted at the next session kept, so it is
 * never read as a gain or a loss.
 */
export function totalOf(accounts: Account[]): ValuePoint[] {
  if (accounts.length === 0) return [];
  const byDate = accounts.map((account) => new Map(account.sessions.map((point) => [point.date, point])));
  const dates = [...new Set(accounts.flatMap((account) => account.sessions.map((point) => point.date)))].sort();
  const total: ValuePoint[] = [];
  let carried = 0;
  for (const date of dates) {
    const points = byDate.map((dates) => dates.get(date));
    const flows = points.reduce((sum, p) => sum + (p?.net_deposits ?? 0), 0);
    if (points.some((p) => p === undefined)) {
      // Before the first session kept, a flow is already inside that session's value.
      if (total.length > 0) carried += flows;
      continue;
    }
    total.push({
      date,
      value: points.reduce((sum, p) => sum + p!.value, 0),
      net_deposits: flows + (total.length > 0 ? carried : 0),
      spy_close: points.find((p) => p!.spy_close !== null)?.spy_close ?? null,
    });
    carried = 0;
  }
  return total;
}

/** The accounts whose money is real: the only ones a total may add. */
export const realAccounts = (accounts: Account[]): Account[] => accounts.filter((account) => !account.paper);

/** One row's figures in the accounts table. A figure that depends on a missing fact is null, never 0. */
export type AccountFigures = {
  /** Positions plus cash at the latest close. */
  total: number | null;
  /** How many different stocks and funds are held. */
  holdings: number;
  /** The value of all positions, long plus short, as a share of the total. */
  invested: number | null;
  today: number | null;
  /** A year of dividends at each holding's current rate, as a share of the total; null when any holding's is unknown. */
  yield: number | null;
  since_start: number | null;
  spy: number | null;
};

/** The figures of an account, or of one part of it when `part` is given. */
export function accountFigures(account: Account, part?: AccountPart): AccountFigures {
  const sessions = part ? part.sessions : account.sessions;
  const held = part ? account.holdings.filter((holding) => holding.deployment_id === part.deployment_id) : account.holdings;
  const performance = performanceOf(sessions);
  const total = performance.value;
  const whole = total !== null && total > 0 ? total : null;
  const dividends = held.reduce<number | null>((sum, holding) => (sum === null || holding.yearly_dividends === null ? null : sum + holding.yearly_dividends), 0);
  return {
    total,
    holdings: new Set(held.map((holding) => holding.symbol)).size,
    invested: whole === null ? null : held.reduce((sum, holding) => sum + Math.abs(holding.value), 0) / whole,
    today: performance.today,
    yield: whole === null || dividends === null ? null : dividends / whole,
    since_start: performance.since_start,
    spy: performance.spy_since_start,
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
  return account.name.toLowerCase().includes(words) || account.holdings.some((holding) => holding.symbol.toLowerCase() === words);
}
