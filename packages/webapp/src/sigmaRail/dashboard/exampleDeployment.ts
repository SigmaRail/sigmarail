import type { DeploymentBook } from "./deploymentBook";
import type { ValuePoint } from "./performance";

/**
 * Example paper deployments only (issue 1654): example names and figures, shown under an
 * "Example figures" label, and only while no paper deployment exists. Nothing real is mixed into
 * a section that shows them. Accounts are never examples (issue 1659).
 */
const ACCOUNT = [
  100000, 100400, 100150, 100900, 101600, 101300, 102100, 102800, 102500, 103400, 104100, 103700, 103900, 104800, 105600,
  105200, 104600, 105300, 106200, 106900, 106500, 107400, 108100, 107800, 107200, 108000, 108900, 109600, 109300, 110200,
];
const SPY = [
  700, 702.1, 699.3, 703.5, 706.3, 705.6, 708.4, 710.5, 707.7, 711.9, 714.7, 712.6, 711.2, 714, 717.5, 716.1, 711.9, 713.3,
  716.8, 719.6, 718.2, 721, 723.8, 722.4, 719.6, 721.7, 724.5, 727.3, 725.9, 728.7,
];

/** Weekdays from a first date: the example's sessions. */
function weekdays(first: string, count: number): string[] {
  const out: string[] = [];
  const day = new Date(`${first}T00:00:00Z`);
  while (out.length < count) {
    if (day.getUTCDay() !== 0 && day.getUTCDay() !== 6) out.push(day.toISOString().slice(0, 10));
    day.setUTCDate(day.getUTCDate() + 1);
  }
  return out;
}

const SESSIONS = weekdays("2026-11-02", ACCOUNT.length + 1);

export const EXAMPLE_BOOK: DeploymentBook = {
  first_session: SESSIONS[0],
  account: ACCOUNT.map((account_value, index) => ({ date: SESSIONS[index], account_value, spy_close: SPY[index] })),
  holdings: [
    { symbol: "AAAA", quantity: 120, entry_price: 84.2, last_price: 96.75, stop_price: 89.5, exit_due: null },
    { symbol: "BBBB", quantity: 310, entry_price: 31.1, last_price: 33.4, stop_price: 30.2, exit_due: null },
    { symbol: "CCCC", quantity: 75, entry_price: 142, last_price: 131.6, stop_price: 132.5, exit_due: "Its close is below its stop." },
    { symbol: "DDDD", quantity: 200, entry_price: 55.3, last_price: 58.9, stop_price: null, exit_due: "It left the strategy's Universe." },
  ],
  next_session: SESSIONS[ACCOUNT.length],
  orders: [
    { symbol: "CCCC", side: "sell", quantity: 75, order_type: "Market on close", reason: "Its close is below its stop." },
    { symbol: "DDDD", side: "sell", quantity: 200, order_type: "Market on close", reason: "It left the strategy's Universe." },
    { symbol: "EEEE", side: "buy", quantity: 160, order_type: "Market on close", reason: "It is the highest-ranked stock not yet held." },
  ],
  market_rules: [
    { measure: "spy-200d", rule: "Buys only while SPY is above its 200-day average.", holds: true },
    { measure: "sp500-20d", rule: "Buys only while more than 50% of S&P 500 stocks are above their 20-day average.", holds: false },
  ],
};

const series = (count: number, value: (index: number) => number, deposits: Record<number, number> = {}): ValuePoint[] =>
  Array.from({ length: count }, (_, index) => ({ date: SESSIONS[index], value: Math.round(value(index)), net_deposits: deposits[index] ?? 0, spy_close: SPY[index] }));

const N = ACCOUNT.length;
const spy = (index: number) => SPY[index] / SPY[0];

export type ExampleDeployment = {
  deployment_id: string;
  strategy: string;
  running: boolean;
  state: string;
  alerts_needing_person: number;
  sessions: ValuePoint[];
};

const deployment = (deployment_id: string, strategy: string, sessions: ValuePoint[], alerts_needing_person = 0, running = true): ExampleDeployment => ({
  deployment_id,
  strategy,
  running,
  state: running ? "Running" : "Stopped",
  alerts_needing_person,
  sessions,
});

/** Three paper deployments: two running, one stopped. Never part of an account. */
export const EXAMPLE_PAPER: ExampleDeployment[] = [
  deployment("example-breakout", "Example breakout strategy", series(N, (i) => ACCOUNT[i])),
  deployment("example-pullback", "Example pullback strategy", series(N, (i) => 50000 * (1 + 0.4 * (spy(i) - 1) - 0.0008 * i)), 2),
  deployment("example-rotation", "Example rotation strategy", series(18, (i) => ACCOUNT[i] / 4), 0, false),
];

/** How many alerts an example row has, so nobody reads it as an alert of their own. */
export function exampleAlertWords(count: number): string {
  if (count === 0) return "None";
  return count === 1 ? "1 example alert" : `${count} example alerts`;
}

/** An example deployment's detail: its own value over time, with the example holdings, orders and rules. */
export function exampleDetail(deploymentId: string): { deployment: ExampleDeployment; book: DeploymentBook } | null {
  const found = EXAMPLE_PAPER.find((d) => d.deployment_id === deploymentId);
  if (!found) return null;
  return { deployment: found, book: { ...EXAMPLE_BOOK, account: found.sessions.map((p) => ({ date: p.date, account_value: p.value, spy_close: p.spy_close })) } };
}
