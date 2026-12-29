/**
 * What the Dashboard needs for the accounts, which no service returns yet (issue 1654). The names
 * are the shape a later backend change serves; until then only the example module fills it.
 *
 * An account's value counts once. A part's value is a share of its account's, never added to it.
 */

import type { ValuePoint } from "./performance";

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
};

export type Account = {
  account_id: string;
  name: string;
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

/** The accounts' value and deposits added per session; a session any account lacks is left out. */
export function totalOf(accounts: Account[]): ValuePoint[] {
  if (accounts.length === 0) return [];
  const byDate = accounts.map((account) => new Map(account.sessions.map((point) => [point.date, point])));
  return accounts[0].sessions
    .filter((point) => byDate.every((dates) => dates.has(point.date)))
    .map((point) => {
      const points = byDate.map((dates) => dates.get(point.date)!);
      return {
        date: point.date,
        value: points.reduce((sum, p) => sum + p.value, 0),
        net_deposits: points.reduce((sum, p) => sum + p.net_deposits, 0),
        spy_close: points.find((p) => p.spy_close !== null)?.spy_close ?? null,
      };
    });
}
