import { render, screen } from "@testing-library/react";

import type { TradeStep } from "../../api/runFacts";
import { TradeExplanation } from "./TradeExplanation";
import {
  alphaRow,
  breakout,
  buyOrder,
  closeRow,
  foxaTrade,
  noStopsRow,
  openRow,
  ordersRow,
  portfolioRow,
  screenRow,
  stopsRow,
  tradeFacts,
  type ExplainedFacts,
} from "./tradeFacts.fixture";

const words = {
  rule: (_slot: string, id: string) => `rule ${id}`,
  valueRead: (path: string, value: unknown) => ({ label: path, value: value === true ? "yes" : String(value) }),
};

const show = (facts: ExplainedFacts, openedOn = "2024-07-01") => render(<TradeExplanation facts={facts} openedOn={openedOn} words={words} />);
/** Each step's lines, the heading and its day first. */
const steps = () => screen.getAllByTestId("trade-step").map((step) => [...step.querySelectorAll("h3, h4, time, p")].map((el) => el.textContent));
const step = (row: TradeStep, extra: Partial<ExplainedFacts> = {}) => {
  show(tradeFacts({ rows: [row], ...extra }));
  return steps()[0];
};

describe("why this trade, drawn from the trade view (#1559)", () => {
  it("draws a closed trade's steps in order, with what the run didn't record", () => {
    show(tradeFacts());
    expect(screen.getByText("1 Jul 2024 → 10 Mar 2025")).toBeTruthy();
    expect(steps()).toEqual([
      [
        "Why it was picked",
        "Universe",
        "28 Jun 2024",
        "In the Universe: yes",
        "Screen row: Not recorded",
        "Alpha",
        "28 Jun 2024",
        "Setup: breakout",
        "Alpha rule: Breakout",
        "Session high at a new 90-day high: yes",
        "Risk switch: on (score 1.0)",
        "Market signals: Not recorded",
      ],
      [
        "How much to buy",
        "28 Jun 2024",
        "Requested: 25% of equity",
        "Target: 20% of equity",
        "Scaled at 20% of equity. Capped at the 20% limit per position.",
        "Limits: at most 5 positions.",
      ],
      [
        "Orders and fills",
        "Buy 100 shares, market on close.",
        "Target: 20% of equity",
        "Execution rule: Buy at the close",
        "Filled 100 at $34.50 on 1 Jul 2024; fees $1.00. Slippage $1.73 (5.0 bps).",
      ],
      ["Stops", "1 Jul 2024: stop in force $31.20", "Risk rule: Initial stop"],
      [
        "What closed the trade",
        "10 Mar 2025",
        'Sold by the rule "Risk off", decided on 7 Mar 2025.',
        "Risk rule: Risk off",
        "Risk switch: off (score 0.0)",
        "Market signals: Breadth: 0.4",
      ],
    ]);
  });

  it("says a trade is still open, and when the run stopped with an error", () => {
    const facts = tradeFacts({ trade: { ...foxaTrade, exit_session: null, open: true }, rows: [openRow], failure: { session: "2025-03-10", error: "boom" } });
    show(facts);
    expect(screen.getByText("1 Jul 2024, still open")).toBeTruthy();
    expect(steps()).toEqual([
      ["What closed the trade", "The trade was still open at the end of the run.", "The run stopped with an error on 10 Mar 2025."],
    ]);
  });

  it("doesn't mention an error for a trade that closed before it", () => {
    expect(step(closeRow, { failure: { session: "2025-06-30", error: "boom" } }).join(" ")).not.toContain("stopped with an error");
  });

  it("says when no stop was set, and when the run didn't record its stops", () => {
    expect(step(noStopsRow)).toEqual(["Stops", "No stop was set."]);
  });

  it("shows a gap in the stops as served", () => {
    expect(step({ ...stopsRow, changes: [], gap: "Not recorded" })).toEqual(["Stops", "Stops: Not recorded"]);
  });

  it("tells no limits applied from limits not recorded", () => {
    expect(step({ ...portfolioRow, limited_by: [], limits: null })).toContain("No limit cut this target.");
  });

  it("never says no limit cut the target when the run didn't record it", () => {
    const lines = step({ ...portfolioRow, limited_by: null, limited_by_gap: "Not recorded" });
    expect(lines).toContain("Limits: Not recorded");
    expect(lines).not.toContain("No limit cut this target.");
  });

  it("shows a risk switch with no score, and leaves it out when the view has none", () => {
    const line = step({ ...alphaRow, risk_switch: { on: true, score: null, gap: "No value", signals: [], signals_gap: null } });
    expect(line.slice(-1)).toEqual(["Risk switch: on. Score: No value"]);
  });

  it("leaves the risk switch out when the view has none", () => {
    expect(step({ ...alphaRow, risk_switch: null }).join(" ")).not.toContain("Risk switch");
  });

  it("says a stop sold the trade", () => {
    const row = { ...closeRow, how: "stop" as const, stop: 31.2, rule: null, rules: [], risk_switch: null, gap: "Not recorded" };
    expect(step(row)).toEqual(["What closed the trade", "10 Mar 2025", "Its stop, set at $31.20, sold it.", "Rule: Not recorded"]);
  });

  it("names no closing rule when more than one could have closed it", () => {
    const rules = [
      { slot: "risk", id: "r2", label: "Risk off", status: "matched", gap: null, values: [] },
      { slot: "portfolio", id: "p3", label: "p3", status: "matched", gap: null, values: [] },
    ];
    expect(step({ ...closeRow, rule: null, rules, risk_switch: null, gap: "Not recorded" })).toEqual([
      "What closed the trade",
      "10 Mar 2025",
      "More than one rule could have closed this trade, and the run doesn't record which.",
      "Risk rule: Risk off",
      "Portfolio rule: rule p3",
    ]);
  });

  it("names no deciding rule for an order when more than one could have led to it", () => {
    const traced = [breakout, { ...breakout, id: "a2", label: "Pullback", values: [] }];
    expect(step({ step: "orders", orders: [{ ...buyOrder, traced_rules: traced, decided_by_gap: "Not recorded", rule: null, fills: [] }] })).toEqual([
      "Orders and fills",
      "Buy 100 shares, market on close.",
      "Target: 20% of equity",
      "More than one rule could have led to this order, and the run doesn't record which.",
      "Alpha rule: Breakout",
      "Session high at a new 90-day high: yes",
      "Alpha rule: Pullback",
    ]);
  });

  it("shows a fill's missing cost, and a rule that was passed over, in the server's words", () => {
    const fill = { ...buyOrder.fills[0]!, slippage: null, slippage_bps: null, slippage_gap: "Not recorded" };
    const lines = step({ ...ordersRow, orders: [{ ...buyOrder, fills: [fill] }] });
    expect(lines.slice(-1)).toEqual(["Filled 100 at $34.50 on 1 Jul 2024; fees $1.00. Slippage Not recorded."]);
  });

  it("shows the reason a rule was passed over, and no rule that simply didn't match", () => {
    const skipped = { ...breakout, id: "a2", label: "Pullback", status: "skipped", gap: "Not checked: no reason was recorded", values: [] };
    const missed = { ...breakout, id: "a3", label: "Reversal", status: "false", values: [] };
    expect(step({ ...screenRow, row_gap: null, rules: [{ ...skipped, slot: "universe" }, missed] })).toEqual([
      "Why it was picked",
      "Universe",
      "28 Jun 2024",
      "In the Universe: yes",
      "Universe rule: Pullback",
      "Not checked: no reason was recorded",
    ]);
  });

  it("says which lot was opened, which of two trades is shown, and that no strategy copy is stored", () => {
    show(tradeFacts({ trade: { ...foxaTrade, trades_opened_in_session: 2, note: "No copy of the strategy is stored with this run." } }), "2024-08-05");
    expect(screen.getByText("This lot was bought on 5 Aug 2024, in a trade that opened on 1 Jul 2024. The whole trade is explained here.")).toBeTruthy();
    expect(screen.getByText("2 trades in FOXA opened on 1 Jul 2024. This explains the first, which may not be the row you opened.")).toBeTruthy();
    expect(screen.getByText("No copy of the strategy is stored with this run.")).toBeTruthy();
  });
});
