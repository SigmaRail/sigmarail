/** Four small accounts with figures worked by hand, for the accounts table's tests. */
import type { Account, AccountHolding } from "./accountBook";
import type { ValuePoint } from "./performance";

const sessions = (values: number[], spy: number[]): ValuePoint[] => values.map((value, i) => ({ date: `2026-12-0${i + 1}`, value, net_deposits: 0, spy_close: spy[i] }));
const held = (symbol: string, value: number, deployment_id: string | null, yearly_dividends: number | null): AccountHolding => ({
  symbol,
  value,
  today: 0,
  bought_on: null,
  cost: null,
  spy_close_at_buy: null,
  deployment_id,
  yearly_dividends,
});
const byHand = (values: number[], spy: number[]) => ({ kind: "by_hand" as const, deployment_id: null, strategy: null, state: null, alerts_needing_person: null, sessions: sessions(values, spy) });

/** 1,000 after 800 and 900: +11.1% today, +25.0% since the start; 600 of it in positions; one dividend unknown. */
export const ALPHA: Account = {
  account_id: "a",
  name: "Alpha",
  broker: "North",
  paper: false,
  cash: 400,
  sessions: sessions([800, 900, 1000], [100, 105, 110]),
  parts: [
    { kind: "deployment", deployment_id: "d1", strategy: "Trend", state: "Running", alerts_needing_person: 2, sessions: sessions([240, 270, 300], [100, 105, 110]) },
    byHand([560, 630, 700], [100, 105, 110]),
  ],
  holdings: [held("AAA", 300, "d1", 6), held("AAA", 200, null, 4), held("BBB", 100, null, null)],
};
/** 2,100 after 2,000: +5.0%; half in one holding paying 21 a year, so a 1.0% yield. */
export const BETA: Account = {
  account_id: "b",
  name: "Beta",
  broker: "South",
  paper: false,
  cash: 1050,
  sessions: sessions([2000, 2100], [100, 110]),
  parts: [byHand([2000, 2100], [100, 110])],
  holdings: [held("CCC", 1050, null, 21)],
};
/** A paper account: 450 after 500, nothing held. */
export const GAMMA: Account = { account_id: "c", name: "Gamma", broker: null, paper: true, cash: 450, sessions: sessions([500, 450], [100, 110]), parts: [], holdings: [] };
/** No session yet: every figure but the count of holdings is unknown. */
export const DELTA: Account = { account_id: "d", name: "Delta", broker: "North", paper: false, cash: null, sessions: [], parts: [], holdings: [] };
