import type {
  TradeAlphaRow,
  TradeCloseRow,
  TradeFacts,
  TradeOrder,
  TradeOrdersRow,
  TradePortfolioRow,
  TradeRule,
  TradeScreenRow,
  TradeStopsRow,
  TradeSummary,
} from "../../api/runFacts";

/*
 * Made-up answers of the run-facts `trade` view, for tests and stories (#1559): 100 FOXA shares
 * bought on 1 Jul 2024 on a signal of 28 Jun, and sold on 10 Mar 2025 when the risk switch turned off.
 */

export const breakout: TradeRule = {
  slot: "alpha",
  id: "a1",
  label: "Breakout",
  status: "matched",
  gap: null,
  values: [{ field: "row.breakout_signal", title: "Session high at a new 90-day high", value: true, gap: null }],
};

const riskOff: TradeRule = { slot: "risk", id: "r2", label: "Risk off", status: "matched", gap: null, values: [] };

export const screenRow: TradeScreenRow = {
  step: "screen",
  session: "2024-06-28",
  row_gap: "Not recorded",
  included: true,
  rules: [],
};

export const alphaRow: TradeAlphaRow = {
  step: "alpha",
  session: "2024-06-28",
  setup: "breakout",
  setup_source: "order",
  rule: breakout,
  gap: null,
  rules: [breakout],
  risk_switch: { on: true, score: 1, gap: null, signals: null, signals_gap: "Not recorded" },
};

export const portfolioRow: TradePortfolioRow = {
  step: "portfolio",
  session: "2024-06-28",
  requested_weight: 0.25,
  requested_quantity: null,
  requested_gap: null,
  target_weight: 0.2,
  target_quantity: null,
  gap: null,
  limited_by: [{ symbol: "FOXA", status: "scaled", weight: 0.2, reason: "capped to max_weight 0.2" }],
  limited_by_gap: null,
  limits: { max_positions: 5 },
  rules: [],
  risk_switch: null,
};

export const buyOrder: TradeOrder = {
  order_id: 7,
  session: "2024-07-01",
  order_type: "moc",
  status: "filled",
  quantity: 100,
  limit: null,
  stop: null,
  target_weight: 0.2,
  target_quantity: null,
  decided_by: null,
  decided_by_gap: null,
  traced_rules: [],
  rule: { slot: "execution", id: "e1", label: "Buy at the close" },
  fills: [{ time: "2024-07-01T16:00:00", quantity: 100, price: 34.5, fee: 1, slippage: 1.725, slippage_bps: 5, slippage_gap: null }],
};

export const ordersRow: TradeOrdersRow = { step: "orders", orders: [buyOrder] };

export const stopsRow: TradeStopsRow = {
  step: "stops",
  changes: [{ session: "2024-07-01", stop: 31.2, rule: { slot: "risk", id: "r1", label: "Initial stop" }, split: false }],
  gap: null,
  text: null,
};

export const noStopsRow: TradeStopsRow = { step: "stops", changes: [], gap: null, text: "No stop was set." };

export const closeRow: TradeCloseRow = {
  step: "close",
  session: "2025-03-10",
  decided_on: "2025-03-07",
  how: "rule",
  stop: null,
  rule: riskOff,
  rules: [riskOff],
  risk_switch: { on: false, score: 0, gap: null, signals: [{ field: "mkt.breadth", title: "Breadth", value: 0.4, gap: null }], signals_gap: null },
  gap: null,
  text: null,
};

export const openRow: TradeCloseRow = {
  step: "close",
  session: null,
  decided_on: null,
  how: "open",
  stop: null,
  rule: null,
  rules: [],
  risk_switch: null,
  gap: null,
  text: "The trade was still open at the end of the run.",
};

export const foxaTrade: TradeSummary = {
  ticker: "FOXA",
  entry_session: "2024-07-01",
  exit_session: "2025-03-10",
  open: false,
  setup: "breakout",
  trades_opened_in_session: 1,
  trade_shown: 1,
  strategy_copy: true,
  note: null,
};

export type ExplainedFacts = TradeFacts & { trade: TradeSummary };

export function tradeFacts(extra: Partial<ExplainedFacts> = {}): ExplainedFacts {
  return {
    run_id: "run-1",
    view: "trade",
    source: "v3_sessions",
    sessions_total: 252,
    last_session: "2025-06-30",
    reason: null,
    trade: foxaTrade,
    rows: [screenRow, alphaRow, portfolioRow, ordersRow, stopsRow, closeRow],
    ...extra,
  };
}
