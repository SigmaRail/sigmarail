import type { Account, AccountHolding, AccountPart } from "./accountBook";
import type { DeploymentBook } from "./deploymentBook";
import type { ValuePoint } from "./performance";

/**
 * Example figures only (issue 1654): example names and figures, shown under an "Example figures"
 * label. A section shows them only while nothing real exists for it, and nothing real is mixed
 * into a section that shows them.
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

const MOMENTUM = deployment("example-momentum", "Example momentum strategy", series(N, (i) => ACCOUNT[i]), 1);
const TREND = deployment("example-trend", "Example trend strategy", series(N, (i) => 60000 * spy(i) * (1 - 0.0005 * i)));
const DIVIDEND = deployment("example-dividend", "Example dividend strategy", series(N, (i) => 50000 * (1 + 0.6 * (spy(i) - 1))));

/** Three paper deployments: two running, one stopped. Never part of an account. */
export const EXAMPLE_PAPER: ExampleDeployment[] = [
  deployment("example-breakout", "Example breakout strategy", series(N, (i) => ACCOUNT[i])),
  deployment("example-pullback", "Example pullback strategy", series(N, (i) => 50000 * (1 + 0.4 * (spy(i) - 1) - 0.0008 * i)), 2),
  deployment("example-rotation", "Example rotation strategy", series(18, (i) => ACCOUNT[i] / 4), 0, false),
];

/** A year of dividends as a share of a holding's value. XOM has none here, so its account's yield is unknown. */
const DIVIDEND_RATE: Record<string, number> = { NVDA: 0, AVGO: 0.012, AAPL: 0.005, MSFT: 0.007, JPM: 0.02, KO: 0.03, JNJ: 0.03, PG: 0.025, VTI: 0.013, BND: 0.035, VOO: 0.012 };

/** One example holding: its share of the part that holds it, the session it was bought, and its gain since. */
type Held = [symbol: string, weight: number, boughtAt: number | null, gain: number | null, today: number];

function holdingsOf(part: AccountPart, held: Held[]): AccountHolding[] {
  const value = part.sessions[part.sessions.length - 1].value;
  return held.map(([symbol, weight, boughtAt, gain, today]) => {
    const worth = Math.round(value * weight);
    return {
      symbol,
      value: worth,
      today,
      bought_on: boughtAt === null ? null : SESSIONS[boughtAt],
      cost: gain === null ? null : Math.round(worth / (1 + gain)),
      spy_close_at_buy: boughtAt === null ? null : SPY[boughtAt],
      deployment_id: part.deployment_id,
      yearly_dividends: symbol in DIVIDEND_RATE ? Math.round(worth * DIVIDEND_RATE[symbol]) : null,
    };
  });
}

function account(account_id: string, name: string, broker: string, deployments: Array<[ExampleDeployment, Held[]]>, byHand: ValuePoint[], heldByHand: Held[]): Account {
  const hand: AccountPart = { kind: "by_hand", deployment_id: null, strategy: null, state: null, alerts_needing_person: null, sessions: byHand };
  const own = deployments.map(([d]): AccountPart => ({ kind: "deployment", deployment_id: d.deployment_id, strategy: d.strategy, state: d.state, alerts_needing_person: d.alerts_needing_person, sessions: d.sessions }));
  const parts = [...own, hand];
  // The account is its parts added up, so each dollar counts once.
  const sessions = byHand.map((point, index) => ({ ...point, value: parts.reduce((sum, part) => sum + part.sessions[index].value, 0) }));
  const holdings = [...own.flatMap((part, index) => holdingsOf(part, deployments[index][1])), ...holdingsOf(hand, heldByHand)];
  return { account_id, name, broker, paper: false, sessions, parts, holdings, cash: sessions[sessions.length - 1].value - holdings.reduce((sum, holding) => sum + holding.value, 0) };
}

/**
 * Three accounts. The first takes a $10,000 deposit on its 13th session, which is not a gain. Its
 * AAPL is held by a deployment and by hand, and its KO came with no buy date or cost.
 */
export const EXAMPLE_ACCOUNTS: Account[] = [
  account(
    "example-brokerage",
    "Example brokerage account",
    "Example broker A",
    [
      [MOMENTUM, [["NVDA", 0.35, 3, 0.18, 0.012], ["AVGO", 0.3, 8, 0.09, -0.004], ["AAPL", 0.3, 14, 0.04, 0.006]]],
      [TREND, [["MSFT", 0.5, 0, 0.03, 0.003], ["JPM", 0.45, 5, -0.02, -0.007]]],
    ],
    series(N, (i) => 90000 * spy(i) + (i >= 12 ? 10000 : 0), { 12: 10000 }),
    [["AAPL", 0.4, 0, 0.07, 0.006], ["MSFT", 0.3, 12, 0.01, 0.003], ["KO", 0.2, null, null, 0.001]],
  ),
  account(
    "example-retirement",
    "Example retirement account",
    "Example broker B",
    [[DIVIDEND, [["JNJ", 0.5, 0, 0.05, 0.002], ["PG", 0.45, 2, 0.02, -0.001]]]],
    series(N, (i) => 100000 * spy(i)),
    [["VTI", 0.6, 0, 0.04, 0.004], ["BND", 0.3, 0, 0.005, 0.0]],
  ),
  // No deployment trades here, and one holding's dividends are not known, so its yield reads Unknown.
  account("example-savings", "Example savings account", "Example broker A", [], series(N, (i) => 40000 * spy(i)), [["VOO", 0.7, 0, 0.04, 0.004], ["XOM", 0.25, 6, 0.01, -0.002]]),
];

/** How many alerts an example row has, so nobody reads it as an alert of their own. */
export function exampleAlertWords(count: number): string {
  if (count === 0) return "None";
  return count === 1 ? "1 example alert" : `${count} example alerts`;
}

/** The example account an example deployment trades in; null for a paper deployment. */
export const exampleAccountOf = (deploymentId: string): Account | null =>
  EXAMPLE_ACCOUNTS.find((a) => a.parts.some((part) => part.deployment_id === deploymentId)) ?? null;

/** An example deployment's detail: its own value over time, with the example holdings, orders and rules. */
export function exampleDetail(deploymentId: string): { deployment: ExampleDeployment; book: DeploymentBook } | null {
  const found = [MOMENTUM, TREND, DIVIDEND, ...EXAMPLE_PAPER].find((d) => d.deployment_id === deploymentId);
  if (!found) return null;
  return { deployment: found, book: { ...EXAMPLE_BOOK, account: found.sessions.map((p) => ({ date: p.date, account_value: p.value, spy_close: p.spy_close })) } };
}
