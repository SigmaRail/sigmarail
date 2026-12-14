import type { SlotRow } from "../runSlots/runSlotModel";
import { decisionEntries, findEntry, startSession, valueWords, type DecisionRows, type DecisionWords } from "./tradeDecisionEntries";

// Synthetic rows shaped as runFacts returns them for one ticker (ADR 0061), after the MRNA trade on
// run 1e7b3765: a breakout signal on 19 Aug, a market-on-close entry on 28 Aug, a stop on 31 Aug.

const words: DecisionWords = {
  rule: (_slot, id) => `rule ${id}`,
  riskAction: (a) => (a.kind === "set_stop" ? `Set the stop ($${a.price?.toFixed(2)}), by rule ${a.rule}` : `${a.kind}, by rule ${a.rule}`),
  valueRead: (path, value) => ({ label: path, value: valueWords(value, null) }),
};

const signal = (session: string, setup = "a1", direction = "up", period_days = 10): SlotRow => ({
  session,
  data_through: session,
  skipped: null,
  traces: [
    {
      symbol: "MRNA",
      stopped_by: "a1",
      rules: [
        {
          id: "a1",
          status: "matched",
          unknown: [],
          read: { "row.breakout_signal": true },
          effects: [{ kind: "insight", direction, period_days, setup, symbol: "MRNA" }],
        } as never,
      ],
    },
  ],
});
const quiet = (session: string): SlotRow => ({
  session,
  data_through: session,
  skipped: null,
  traces: [{ symbol: "MRNA", rules: [{ id: "a1", status: "false", unknown: [], effects: [], read: { "row.breakout_signal": false } } as never] }],
});
const empty = (session: string, extra: Record<string, unknown> = {}): SlotRow => ({ session, data_through: session, skipped: null, traces: [], ...extra });

const openIntent = { symbol: "MRNA", quantity: 25, order_type: "moc", tag: "v3:e1", reason: { setup: "a1", target_quantity: 25, target_weight: null } };
const filledOrder = {
  order_id: 88,
  symbol: "MRNA",
  quantity: 25,
  order_type: "moc",
  tag: "v3:e1",
  setup: "a1",
  status: "filled",
  submitted_for: "2026-08-28",
  fill_price: 138.058995,
  fill_quantity: 25,
  fees: 1.0,
  events: [
    { status: "pending", time: "2026-08-28T16:00:00", message: "" },
    { status: "filled", time: "2026-08-28T16:00:00", fill_price: 138.058995, fill_quantity: 25 },
  ],
};

const execution: SlotRow[] = [
  empty("2026-08-27", { intents: [], orders: [] }),
  empty("2026-08-28", { intents: [openIntent], orders: [filledOrder] }),
  empty("2026-08-31", { intents: [], orders: [] }),
];

describe("where a version 3 trade's decisions start (#1212)", () => {
  it("finds the session whose Execution decision placed the opening order, with its setup", () => {
    expect(findEntry(execution, "MRNA", "2026-08-28")).toEqual({ session: "2026-08-28", setup: "a1" });
    expect(findEntry(execution, "MRNA", "2026-08-27")).toBeNull();
    expect(findEntry(execution, "ACME", "2026-08-31")).toBeNull();
  });

  it("starts at the latest matched insight on or before the entry whose setup is the order's", () => {
    const alpha = [signal("2026-08-12"), quiet("2026-08-18"), signal("2026-08-19"), quiet("2026-08-27"), quiet("2026-08-28"), signal("2026-08-31")];
    expect(startSession(alpha, "MRNA", { session: "2026-08-28", setup: "a1" })).toBe("2026-08-19");
  });

  it("starts at the session before the entry when the latest insight's setup differs or none is recorded", () => {
    const alpha = [signal("2026-08-12"), signal("2026-08-19", "a2"), quiet("2026-08-27"), quiet("2026-08-28")];
    expect(startSession(alpha, "MRNA", { session: "2026-08-28", setup: "a1" })).toBe("2026-08-27");
    expect(startSession([quiet("2026-08-27"), quiet("2026-08-28")], "MRNA", { session: "2026-08-28", setup: "a1" })).toBe("2026-08-27");
  });

  it("doesn't count a rule listed only as also true", () => {
    const alsoTrue: SlotRow = {
      ...quiet("2026-08-25"),
      traces: [{ symbol: "MRNA", stopped_by: "a0", also_true: ["a1"], rules: [{ id: "a0", status: "matched", effects: [{ kind: "exclude_from_alpha" }] }] }],
    };
    const alpha = [signal("2026-08-19"), alsoTrue, quiet("2026-08-28")];
    expect(startSession(alpha, "MRNA", { session: "2026-08-28", setup: "a1" })).toBe("2026-08-19");
  });
});

const noRows: DecisionRows = { universe: [], alpha: [], portfolio: [], risk: [], execution: [] };
const window = { ticker: "MRNA", start: "2026-08-19", end: "2026-09-02", entry: "2026-08-28" };
const text = (rows: Partial<DecisionRows>, w = window) =>
  decisionEntries({ ...noRows, ...rows }, w, words).map((e) => [e.slot, e.first, e.last, e.count, e.sentence, e.reason, e.values.map((v) => `${v.label}: ${v.value}`).join(" · ")]);

describe("a version 3 trade's decisions as entries (#1212)", () => {
  it("lists the MRNA trade's signal, entry and fill in session order", () => {
    const alpha = [signal("2026-08-19"), quiet("2026-08-20"), quiet("2026-08-28")];
    expect(text({ alpha, execution })).toEqual([
      ["alpha", "2026-08-19", "2026-08-19", 1, "Signal up for 10 sessions, by rule a1.", null, "row.breakout_signal: yes"],
      ["execution", "2026-08-28", "2026-08-28", 1, "Open: buy 25 shares, market on close.", "Filled 25 at $138.06 on 28 Aug 2026; fees $1.00.", ""],
    ]);
  });

  it("collapses the entry signal's repeats while held into one line; the left column gives the dates", () => {
    const alpha = [signal("2026-08-19"), signal("2026-08-31"), quiet("2026-09-01"), signal("2026-09-02")];
    expect(text({ alpha })).toEqual([
      ["alpha", "2026-08-19", "2026-08-19", 1, "Signal up for 10 sessions, by rule a1.", null, "row.breakout_signal: yes"],
      ["alpha", "2026-08-31", "2026-09-02", 2, "Signalled again while held.", null, ""],
    ]);
    expect(text({ alpha: [signal("2026-08-19"), signal("2026-08-31")] })[1]!.slice(1, 5)).toEqual(["2026-08-31", "2026-08-31", 1, "Signalled again while held."]);
  });

  it("lists a signal while held with another direction or setup as its own entry, between the repeats", () => {
    const alpha = [signal("2026-08-19"), signal("2026-08-31"), signal("2026-09-01", "a1", "down", 5), signal("2026-09-02", "a2"), signal("2026-09-03")];
    expect(text({ alpha }, { ...window, end: "2026-09-03" }).map((r) => r.slice(1, 5))).toEqual([
      ["2026-08-19", "2026-08-19", 1, "Signal up for 10 sessions, by rule a1."],
      ["2026-08-31", "2026-08-31", 1, "Signalled again while held."],
      ["2026-09-01", "2026-09-01", 1, "Signal down for 5 sessions, by rule a1."],
      ["2026-09-02", "2026-09-02", 1, "Signal up for 10 sessions, by rule a1."],
      ["2026-09-03", "2026-09-03", 1, "Signalled again while held."],
    ]);
  });

  it("groups identical entries on neighbouring sessions into a range and a count, and no others", () => {
    const stop = (session: string, price: number): SlotRow => ({
      ...empty(session),
      traces: [{ symbol: "MRNA", rules: [{ id: "r1", status: "matched", effects: [{ kind: "set_stop", price }], read: { "pos.stop": null } } as never] }],
    });
    const risk = [stop("2026-08-31", 98.0053), stop("2026-09-01", 98.0053), empty("2026-09-02"), stop("2026-09-03", 98.0053)];
    expect(text({ risk }, { ...window, end: "2026-09-03" })).toEqual([
      ["risk", "2026-08-31", "2026-09-01", 2, "Set the stop ($98.01), by rule r1.", null, "pos.stop: no value"],
      ["risk", "2026-09-03", "2026-09-03", 1, "Set the stop ($98.01), by rule r1.", null, "pos.stop: no value"],
    ]);
  });

  it("leaves out sessions outside the window and Portfolio's kept decisions; Taken carries its weight and reason", () => {
    const portfolio: SlotRow[] = [
      empty("2026-08-18", { allocation: { decisions: [{ symbol: "MRNA", status: "added", weight: 0.05 }] } }),
      empty("2026-08-28", { allocation: { decisions: [{ symbol: "MRNA", status: "added", weight: 0.0348, reason: "within_limits" }, { symbol: "ACME", status: "added", weight: 0.1 }] } }),
      empty("2026-08-31", { allocation: { decisions: [{ symbol: "MRNA", status: "kept", weight: 0.0348 }] } }),
      empty("2026-09-01", { allocation: { decisions: [{ symbol: "MRNA", status: "skipped", weight: 0, reason: "max_positions" }] } }),
    ];
    const rows = text({ portfolio });
    expect(rows.map((r) => [r[1], r[4]])).toEqual([
      ["2026-08-28", "Taken at 3.48% of equity."],
      ["2026-09-01", "Skipped."],
    ]);
    expect(rows[0]![5]).toMatch(/^[A-Z].*\.$/);
  });

  it("shows one Portfolio entry per session, from the ticker's last decision", () => {
    const portfolio: SlotRow[] = [
      empty("2026-08-28", {
        allocation: {
          decisions: [
            { symbol: "MRNA", status: "capped_max_weight", weight: 0.1, reason: "max_weight" },
            { symbol: "MRNA", status: "scaled", weight: 0.0348, reason: "overflow_scaled" },
          ],
        },
      }),
    ];
    expect(text({ portfolio }).map((r) => [r[1], r[4]])).toEqual([["2026-08-28", "Scaled at 3.48% of equity."]]);
  });

  it("gives a held position's new target its weight; a target of 0 is an exit", () => {
    const portfolio: SlotRow[] = [
      empty("2026-08-31", { allocation: { decisions: [{ symbol: "MRNA", status: "retargeted", weight: 0.05 }] } }),
      empty("2026-09-01", { allocation: { decisions: [{ symbol: "MRNA", status: "increased", weight: 0.06 }] } }),
      empty("2026-09-02", { allocation: { decisions: [{ symbol: "MRNA", status: "retargeted", weight: 0 }] } }),
    ];
    expect(text({ portfolio }).map((r) => [r[1], r[4]])).toEqual([
      ["2026-08-31", "Held at 5% of equity."],
      ["2026-09-01", "Held at 6% of equity."],
      ["2026-09-02", "Exited."],
    ]);
  });

  it("shows a skipped session once, under the first slot that recorded it", () => {
    const skipped = (session: string, reason: string): SlotRow => ({ session, data_through: session, skipped: reason, traces: [] });
    const rows = text({ alpha: [skipped("2026-08-20", "")], portfolio: [skipped("2026-08-20", "")], execution: [skipped("2026-08-20", "")] });
    expect(rows).toEqual([["alpha", "2026-08-20", "2026-08-20", 1, "The strategy decided nothing on this session; no reason was recorded.", null, ""]]);
  });

  it("says a rule could not be decided, naming the values that had none", () => {
    const alpha: SlotRow[] = [
      { ...empty("2026-08-20"), traces: [{ symbol: "MRNA", rules: [{ id: "a1", status: "unknown", unknown: ["row.rs_rating", "row.breakout_signal"], effects: [] }] }] },
    ];
    expect(text({ alpha })[0]![4]).toBe("Rule a1 could not be decided: row.rs_rating and row.breakout_signal had no value on this session.");
  });

  it("marks the Universe entering and leaving, by a rule or by the query", () => {
    const inU = (session: string, rule = "u1"): SlotRow => ({ ...empty(session), traces: [{ symbol: "MRNA", included: true, rules: [{ id: rule, status: "matched", effects: [{ kind: "include" }] }] } as never] });
    const outBy = (session: string): SlotRow => ({ ...empty(session), traces: [{ symbol: "MRNA", included: false, rules: [{ id: "u2", status: "matched", effects: [{ kind: "exclude" }] }] } as never] });
    const universe = [empty("2026-08-18"), inU("2026-08-19"), inU("2026-08-20"), outBy("2026-08-21"), inU("2026-08-24"), empty("2026-08-25")];
    expect(text({ universe }).map((r) => [r[1], r[4]])).toEqual([
      ["2026-08-19", "Entered the Universe, by rule u1."],
      ["2026-08-21", "Left the Universe, by rule u2."],
      ["2026-08-24", "Entered the Universe, by rule u1."],
      ["2026-08-25", "Left the Universe: no longer in the query's results."],
    ]);
  });

  it("lists a Universe change on the start session when the row before it was skipped", () => {
    const inU = (session: string): SlotRow => ({ ...empty(session), traces: [{ symbol: "MRNA", included: true, rules: [] } as never] });
    const skipped: SlotRow = { session: "2026-08-18", data_through: "2026-08-18", skipped: "no_data", traces: [] };
    const universe = [empty("2026-08-14"), skipped, inU("2026-08-19")];
    expect(text({ universe }).filter((r) => r[0] === "universe").map((r) => [r[1], r[4]])).toEqual([
      ["2026-08-19", "Entered the Universe: in the query's results."],
    ]);
  });

  it("says why an Execution target wasn't placed", () => {
    const execution: SlotRow[] = [
      empty("2026-08-28", {
        data_through: "2026-08-27",
        unsized: [{ symbol: "MRNA", target_weight: 0.05, reason: "no price for the data date to convert a weight to shares" }],
      }),
      empty("2026-08-31", { unsized: [{ symbol: "MRNA", target_quantity: 25, reason: "rule e2 matched, but an order price is unknown" }] }),
      empty("2026-09-02", {
        data_through: "2026-09-01",
        unsized: [{ symbol: "MRNA", target_weight: 0.02, reason: "no price for the data date to convert a weight to shares; exit_fraction sized from the position instead" }],
      }),
      {
        ...empty("2026-09-01", { side_changed: [{ symbol: "MRNA", rule: "e3", side: "buy", price: 140.5, target_weight: 0.0001, shares: 0 }] }),
        traces: [{ symbol: "MRNA", rules: [{ id: "e3", status: "matched", effects: [{ kind: "order", order_type: "limit", limit: 140.5, stop: null }] }] }],
      },
    ];
    expect(text({ execution }).map((r) => r[4])).toEqual([
      "Not placed: no close on 27 Aug 2026 to turn the weight into shares.",
      "Not placed: rule e2 matched, but its order price had no value.",
      "Not placed: sized at the $140.50 limit price, the target came to no shares.",
      "Part exit sized from the shares held: no close on 1 Sep 2026 to size it from the target weight.",
    ]);
  });

  it("words each order outcome", () => {
    const order = (status: string, extra: Record<string, unknown> = {}) => ({ ...filledOrder, events: [], status, ...extra });
    const rows = [
      order("partially_filled", { fill_quantity: 10, fill_price: 138.5 }),
      order("pending"),
      order("canceled", { events: [{ status: "canceled", time: "2026-08-31T09:30:00" }] }),
      order("canceled", { expired: true }),
      order("rejected", { events: [{ status: "rejected", time: "2026-08-28T16:00:00", message: "Insufficient buying power" }] }),
    ].map((o) => empty("2026-08-28", { intents: [openIntent], orders: [o] }));
    expect(rows.map((row) => text({ execution: [row] })[0]![5])).toEqual([
      "Partly filled: 10 of 25 shares at $138.50.",
      "Not filled by the end of the run.",
      "Canceled on 31 Aug 2026.",
      "Expired: not filled by the close of 28 Aug 2026.",
      "Rejected: Insufficient buying power.",
    ]);
  });

  it("words an order whose purpose isn't recorded by its side, shares and type", () => {
    const sell = { ...filledOrder, quantity: -8, tag: "manual", setup: null, status: "pending", events: [] };
    const rows = [empty("2026-08-31", { intents: [], orders: [{ ...filledOrder, tag: "manual", setup: null, status: "pending", events: [] }, sell] })];
    expect(text({ execution: rows }).map((r) => r[4])).toEqual(["Buy 25 shares, market on close.", "Sell 8 shares, market on close."]);
  });

  it("orders entries within a session Universe, Alpha, Portfolio, Risk, Execution", () => {
    const rows = text({
      execution,
      portfolio: [empty("2026-08-28", { allocation: { decisions: [{ symbol: "MRNA", status: "added", weight: 0.0348 }] } })],
      alpha: [signal("2026-08-28")],
    }, { ...window, start: "2026-08-28" });
    expect(rows.map((r) => r[0])).toEqual(["alpha", "portfolio", "execution"]);
  });
});

describe("values a rule read (#1212)", () => {
  it("shows each value in its unit, and says when it had none", () => {
    expect([
      valueWords(true, null),
      valueWords(false, null),
      valueWords(null, "price"),
      valueWords(138.059, "price"),
      valueWords(0.0348, "fraction"),
      valueWords(3, "sessions"),
      valueWords(2.456, null),
    ]).toEqual(["yes", "no", "no value", "$138.06", "3.48%", "3 sessions", "2.46"]);
  });
});
