/**
 * What the Dashboard needs for one deployment that no service returns yet (issue 1654). The
 * names are the shape a later backend change serves; until then only the example module fills
 * it, and only while no deployment exists.
 */

/** One session's account value, with SPY's close on the same session. */
export type AccountPoint = { date: string; account_value: number; spy_close: number | null };

export type Holding = {
  symbol: string;
  quantity: number;
  entry_price: number;
  /** The latest stored close; null when it is not stored. */
  last_price: number | null;
  /** The price the strategy's risk rule would sell at; null when no rule sets one. */
  stop_price: number | null;
  /** Why the strategy's rules sell it at the next session, in the rule's words; null when no exit is due. */
  exit_due: string | null;
};

export type PendingOrder = { symbol: string; side: "buy" | "sell"; quantity: number; order_type: string; reason: string };

/** One market rule of the strategy and its result on the session; `holds` is null when not evaluated. */
export type MarketRuleResult = { measure: string; rule: string; holds: boolean | null };

export type DeploymentBook = {
  first_session: string;
  account: AccountPoint[];
  holdings: Holding[];
  next_session: string;
  orders: PendingOrder[];
  market_rules: MarketRuleResult[];
};

/** A holding's gain since entry, as a fraction; null when a price is missing. */
export function holdingGain(holding: Pick<Holding, "entry_price" | "last_price">): number | null {
  if (holding.last_price === null || !(holding.entry_price > 0)) return null;
  return holding.last_price / holding.entry_price - 1;
}

/** How far the last price is above the stop, as a fraction of the last price; negative when below it. */
export function stopDistance(holding: Pick<Holding, "last_price" | "stop_price">): number | null {
  if (holding.last_price === null || holding.stop_price === null || !(holding.last_price > 0)) return null;
  return (holding.last_price - holding.stop_price) / holding.last_price;
}

export type ReturnPoint = { date: string; account: number; spy: number | null };

/** Account value and SPY, each as its return since the first session. */
export function returnsSinceStart(points: AccountPoint[]): ReturnPoint[] {
  const first = points[0];
  if (!first || !(first.account_value > 0)) return [];
  const spyStart = first.spy_close;
  return points.map((point) => ({
    date: point.date,
    account: point.account_value / first.account_value - 1,
    spy: point.spy_close === null || spyStart === null || !(spyStart > 0) ? null : point.spy_close / spyStart - 1,
  }));
}

export function alertCountWords(count: number | undefined): string {
  if (count === undefined) return "Alerts unknown";
  if (count === 0) return "No alerts";
  return count === 1 ? "1 alert" : `${count} alerts`;
}
