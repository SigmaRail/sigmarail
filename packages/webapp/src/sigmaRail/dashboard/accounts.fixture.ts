/** Four small accounts with figures worked by hand, for the accounts table's tests. */
import type { Account, AccountHolding, AccountSession } from "./accountBook";

const sessions = (values: number[], spy: number[]): AccountSession[] => values.map((value, i) => ({ date: `2026-12-0${i + 1}`, total_equity: value, net_deposits: 0, spy_close: spy[i], supported: true }));
const held = (symbol: string, value: number, yearly_dividends: number | null): AccountHolding => ({
  symbol,
  value,
  price_source: "closeunadj",
  price_date: "2026-12-03",
  ret_1d: 0,
  bought_on: null,
  cost: null,
  spy_close_at_buy: null,
  yearly_dividends,
});

/** 1,000 after 800 and 900: +11.1% today, +25.0% since the start; 600 of it in positions; one dividend unknown. */
export const ALPHA: Account = {
  account_id: "a",
  name: "Alpha",
  institution_name: "North",
  paper: false,
  cash_outside_holdings: 400,
  sessions: sessions([800, 900, 1000], [100, 105, 110]),
  holdings: [held("AAA", 300, 6), held("AAA", 200, 4), held("BBB", 100, null)],
};
/** 2,100 after 2,000: +5.0%; half in one holding paying 21 a year, so a 1.0% yield. */
export const BETA: Account = {
  account_id: "b",
  name: "Beta",
  institution_name: "South",
  paper: false,
  cash_outside_holdings: 1050,
  sessions: sessions([2000, 2100], [100, 110]),
  holdings: [held("CCC", 1050, 21)],
};
/** A paper account: 450 after 500, nothing held. */
export const GAMMA: Account = { account_id: "c", name: "Gamma", institution_name: null, paper: true, cash_outside_holdings: 450, sessions: sessions([500, 450], [100, 110]), holdings: [] };
/** No session yet: every figure but the count of holdings is unknown. */
export const DELTA: Account = { account_id: "d", name: "Delta", institution_name: "North", paper: false, cash_outside_holdings: null, sessions: [], holdings: [] };
