import { cleanup, render, screen } from "@testing-library/react";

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
        "Screen values: Not recorded",
        "Alpha",
        "28 Jun 2024",
        "Setup: breakout",
        "Alpha rule: Breakout (matched)",
        "Session high at a new 90-day high: yes",
        "Risk switch: on (score 1.0)",
        "Market signals: Not recorded",
      ],
      [
        "How much to buy",
        "28 Jun 2024",
        "Size the rule asked for: 25% of equity",
        "Target: 20% of equity",
        "Scaled at 20% of equity. Capped at the 20% limit per position.",
        "Limits: at most 5 positions.",
      ],
      [
        "Orders and fills",
        "Buy 100 shares, market on close.",
        "Target after this order: 20% of equity",
        "Execution rule: Buy at the close",
        "Filled 100 shares at $34.50 on 1 Jul 2024; fees $1.00. Slippage $1.73 (5.0 bps).",
      ],
      ["Stops", "1 Jul 2024: stop in force $31.20", "Risk rule: Initial stop"],
      [
        "What closed the trade",
        "10 Mar 2025",
        'Sold by the rule “Risk off”, decided on 7 Mar 2025.',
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

  it("says once that the market signals weren't recorded, under the switch's own score (#1559)", () => {
    const signal = (field: string, title: string, value: unknown, gap: string | null) => ({ field, title, value, gap });
    const lines = (signals: ReturnType<typeof signal>[]) =>
      step({ ...alphaRow, risk_switch: { on: true, score: 1, gap: null, signals, signals_gap: null } }).slice(-2);
    // The run recorded the switch and its score, and no value of the signal behind it.
    expect(lines([signal("mkt.s_risk_off", "Risk-off score", null, "Not recorded")])).toEqual([
      "Risk switch: on (score 1.0)",
      "Market signals: Not recorded",
    ]);
    cleanup();
    expect(lines([signal("mkt.s_risk_off", "Risk-off score", null, "Not recorded"), signal("mkt.breadth", "Breadth", null, "Not recorded")])).toEqual([
      "Risk switch: on (score 1.0)",
      "Market signals: Not recorded",
    ]);
    cleanup();
    // One signal with a value, or two different gaps: each is named with its own.
    expect(lines([signal("mkt.breadth", "Breadth", 0.62, null), signal("mkt.trend", "Trend", null, "No value")])).toEqual([
      "Risk switch: on (score 1.0)",
      "Market signals: Breadth: 0.62 · Trend: No value",
    ]);
    cleanup();
    expect(lines([signal("mkt.breadth", "Breadth", null, "Not recorded"), signal("mkt.trend", "Trend", null, "No value")])).toEqual([
      "Risk switch: on (score 1.0)",
      "Market signals: Breadth: Not recorded · Trend: No value",
    ]);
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
      "Risk rule: Risk off (matched)",
      "Portfolio rule: p3 (matched)",
    ]);
  });

  it("names no deciding rule for an order when more than one could have led to it", () => {
    const traced = [breakout, { ...breakout, id: "a2", label: "Pullback", values: [] }];
    expect(step({ step: "orders", orders: [{ ...buyOrder, traced_rules: traced, decided_by_gap: "Not recorded", rule: null, fills: [] }] })).toEqual([
      "Orders and fills",
      "Buy 100 shares, market on close.",
      "Target after this order: 20% of equity",
      "More than one rule could have led to this order, and the run doesn't record which.",
      "Alpha rule: Breakout",
      "Session high at a new 90-day high: yes",
      "Alpha rule: Pullback",
    ]);
  });

  it("shows a fill's missing cost, and a rule that was passed over, in the server's words", () => {
    const fill = { ...buyOrder.fills[0]!, slippage: null, slippage_bps: null, slippage_gap: "Not recorded" };
    const lines = step({ ...ordersRow, orders: [{ ...buyOrder, fills: [fill] }] });
    expect(lines.slice(-1)).toEqual(["Filled 100 shares at $34.50 on 1 Jul 2024; fees $1.00. Slippage: Not recorded."]);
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

  it("shows a rule that couldn't be decided, with the values served for it, in every step that lists checked rules", () => {
    const values = [
      { field: "mkt.trend", title: "Trend", value: null, gap: "No value" },
      { field: "row.close", title: "Close", value: 34.2, gap: null },
    ];
    const undecided = (slot: string) => ({ slot, id: "x1", label: "Breakout", status: "unknown", gap: null, values });
    const said = (slot: string) => [`${slot} rule: Breakout (could not be decided)`, "Trend: No value · Close: 34.2"];
    show(
      tradeFacts({
        rows: [
          { ...screenRow, rules: [undecided("universe")] },
          { ...alphaRow, rules: [undecided("alpha")], risk_switch: null },
          { ...portfolioRow, rules: [undecided("portfolio")] },
          { ...closeRow, rules: [...closeRow.rules, undecided("risk")], risk_switch: null },
        ],
      }),
    );
    const [picked, howMuch, closed] = steps();
    expect(picked!.slice(5, 7)).toEqual(said("Universe"));
    expect(picked!.slice(-2)).toEqual(said("Alpha"));
    expect(howMuch!.slice(-2)).toEqual(said("Portfolio"));
    expect(closed!.slice(-2)).toEqual(said("Risk"));
  });

  it("names no cause for an undecided rule when the view serves none", () => {
    const undecided = { ...breakout, status: "unknown", values: [] };
    const lines = (rule: typeof undecided) => step({ ...alphaRow, rules: [rule], risk_switch: null }).slice(4);
    expect(lines(undecided)).toEqual(["Alpha rule: Breakout (could not be decided)"]);
  });

  it("says when the values an undecided rule read weren't recorded", () => {
    const undecided = { ...breakout, status: "unknown", gap: "Not recorded", values: [] };
    expect(step({ ...alphaRow, rules: [undecided], risk_switch: null }).slice(4)).toEqual([
      "Alpha rule: Breakout (could not be decided)",
      "Values it read: Not recorded",
    ]);
  });

  it("calls a rule with no label by its id", () => {
    const rule = { slot: "portfolio", id: "p1", label: "p1", status: "matched", gap: null, values: [] };
    expect(step({ ...closeRow, rule, rules: [rule], risk_switch: null })).toEqual([
      "What closed the trade",
      "10 Mar 2025",
      'Sold by the rule “p1”, decided on 7 Mar 2025.',
    ]);
  });

  it("names the closing rule once, then the values it read", () => {
    const rule = { ...closeRow.rule!, values: [{ field: "row.close", title: "Close", value: 34.2, gap: null }] };
    expect(step({ ...closeRow, rule, rules: [rule], risk_switch: null }).slice(2)).toEqual([
      'Sold by the rule “Risk off”, decided on 7 Mar 2025.',
      "Close: 34.2",
    ]);
  });

  it.each([
    ["limit_day", 34, null, " Limit price: $34.00."],
    ["stop_market_day", null, 31.2, " Stop price: $31.20."],
    ["stop_limit_day", 34, 31.2, " Limit price: $34.00. Stop price: $31.20."],
  ])("shows the price of a %s order", (order_type, limit, stop, prices) => {
    const line = step({ ...ordersRow, orders: [{ ...buyOrder, order_type, limit, stop }] })[1]!;
    expect(line.startsWith("Buy 100 shares, ")).toBe(true);
    expect(line.slice(line.indexOf("."))).toBe(`.${prices}`);
  });

  it("names each value a fill is missing, and only those", () => {
    const fill = buyOrder.fills[0]!;
    const said = (more: Partial<typeof fill>) => {
      const { unmount } = show(tradeFacts({ rows: [{ ...ordersRow, orders: [{ ...buyOrder, fills: [{ ...fill, ...more }] }] }] }));
      const line = steps()[0]!.at(-1);
      unmount();
      return line;
    };
    const slippage = { slippage: null, slippage_bps: null, slippage_gap: "Not recorded" };
    expect(said({ price: null, fee: null, ...slippage })).toBe(
      "Filled 100 shares on 1 Jul 2024. Price: Not recorded. Fees: Not recorded. Slippage: Not recorded.",
    );
    expect(said({ fee: null })).toBe("Filled 100 shares at $34.50 on 1 Jul 2024. Fees: Not recorded. Slippage $1.73 (5.0 bps).");
    expect(said({ quantity: null })).toBe("Filled at $34.50 on 1 Jul 2024; fees $1.00. Shares: Not recorded. Slippage $1.73 (5.0 bps).");
    expect(said({ slippage_bps: null, slippage_gap: "Not recorded" })).toBe(
      "Filled 100 shares at $34.50 on 1 Jul 2024; fees $1.00. Slippage $1.73. Basis points: Not recorded.",
    );
    expect(said({ slippage: null, slippage_gap: "Not recorded" })).toBe(
      "Filled 100 shares at $34.50 on 1 Jul 2024; fees $1.00. Slippage 5.0 bps. Dollar amount: Not recorded.",
    );
  });

  it("says when no stop is in force, and which stop followed a split", () => {
    const changes = [
      { session: "2024-08-05", stop: 15.6, rule: null, split: true },
      { session: "2024-08-06", stop: null, rule: null, split: false },
    ];
    expect(step({ ...stopsRow, changes })).toEqual([
      "Stops",
      "5 Aug 2024: stop in force $15.60, after a split",
      "Rule: Not recorded",
      "6 Aug 2024: no stop in force",
    ]);
  });

  it("says which lot was opened, which of two trades is shown, and that no strategy copy is stored", () => {
    show(tradeFacts({ trade: { ...foxaTrade, trades_opened_in_session: 2, note: "No copy of the strategy is stored with this run." } }), "2024-08-05");
    expect(screen.getByText("This lot was bought on 5 Aug 2024, in a trade that opened on 1 Jul 2024. The whole trade is explained here.")).toBeTruthy();
    expect(screen.getByText("2 trades in FOXA opened on 1 Jul 2024. This explains the first, which may not be the row you opened.")).toBeTruthy();
    expect(screen.getByText("No copy of the strategy is stored with this run.")).toBeTruthy();
  });
});
