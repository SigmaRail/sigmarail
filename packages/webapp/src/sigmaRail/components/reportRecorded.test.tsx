import { render, screen } from "@testing-library/react";

import type { ClosedTradeItem } from "../types";
import { OrderDetailsDialog, orderFacts, orderTimeMs, orderWords, scrubberCandidates, tradeForOrder } from "./reportRecorded";

describe("Run report shows only what the run recorded (#551)", () => {
  it("scrubber: no made-up decision or 8% weight; held only for recorded holdings", () => {
    const rows = scrubberCandidates({
      candidates: [{ ticker: "AAA", close: 10 }, { ticker: "BBB" }, "CCC", { ticker: "DDD", decision: "rejected_risk", target_weight: 0.05 }],
      holdings: ["AAA", { symbol: "CCC" }],
    });
    expect(rows.map((r) => [r.ticker, r.decision, r.target_weight])).toEqual([
      ["AAA", "holding", undefined],
      ["BBB", "none", undefined],
      ["CCC", "holding", undefined],
      ["DDD", "rejected_risk", 0.05],
    ]);
    expect(rows.some((r) => r.decision === "bought" || r.decision === "passed_rank")).toBe(false);
    expect(rows[0]!.price).toBe(10);
  });

  it("scrubber: an unknown recorded decision is not shown", () => {
    expect(scrubberCandidates({ candidates: [{ ticker: "AAA", decision: "maybe" }] })[0]!.decision).toBe("none");
    expect(scrubberCandidates(null)).toEqual([]);
  });

  it("an order with no trade lists only the order's own fields: no profit, win or today's date", () => {
    const facts = orderFacts({ status: "Filled", quantity: 10, fillPrice: 12.5, orderFee: { value: { amount: 1, currency: "USD" } } }, "—", "buy");
    expect(facts).toEqual([
      { label: "Side", value: "Buy" },
      { label: "Status", value: "Filled" },
      { label: "Shares", value: "10" },
      { label: "Fill price", value: "$12.50" },
      { label: "Fees", value: "$1.00" },
    ]);
    expect(orderFacts({}, "—", "—")).toEqual([]);
  });

  it("reads the order-events row's flat fee and filled quantity", () => {
    const facts = orderFacts({ status: "Filled", fillQuantity: 7, fillPrice: 3, orderFeeAmount: 0.35, orderFeeCurrency: "USD" }, "2024-01-02", "buy");
    expect(facts).toContainEqual({ label: "Shares filled", value: "7" });
    expect(facts).toContainEqual({ label: "Fees", value: "$0.35" });
  });

  it("renders the order details without a trade's result", () => {
    render(<OrderDetailsDialog symbol="AAA" facts={orderFacts({ quantity: 5 }, "2024-01-02", "sell")} onClose={() => undefined} />);
    const dialog = screen.getByTestId("order-details");
    expect(dialog).toHaveTextContent("AAA order");
    expect(dialog).toHaveTextContent("2 Jan 2024");
    expect(dialog).not.toHaveTextContent(/\bwin\b|profit|P\/L|return|\bOPEN\b/);
  });
});

describe("An order opens the trade it belongs to (#560)", () => {
  const trade = (id: string, entry: string, exit: string | null): ClosedTradeItem => ({
    id,
    symbol: "AAA",
    entry_time: entry,
    exit_time: exit,
    entry_price: 10,
    direction: "buy",
    quantity: 5,
    profit_loss: 1,
    return_pct: 0.1,
    is_win: true,
  });
  const first = trade("t1", "2024-01-03T14:30:00Z", "2024-01-10T14:30:00Z");
  const second = trade("t2", "2024-02-05T14:30:00Z", "2024-02-12T14:30:00Z");
  const open = trade("t3", "2024-03-01T14:30:00Z", null);
  const trades = [first, second, open, { ...first, id: "b1", symbol: "BBB" }];
  const at = (iso: string) => ({ time: Date.parse(iso) / 1000 });

  it("matches each of two round trips in one symbol by the order's fill time", () => {
    expect(tradeForOrder(at("2024-01-03T14:30:00Z"), "AAA", trades)?.id).toBe("t1");
    expect(tradeForOrder(at("2024-01-10T14:30:00Z"), "aaa", trades)?.id).toBe("t1");
    expect(tradeForOrder(at("2024-02-05T14:30:00Z"), "AAA", trades)?.id).toBe("t2");
    expect(tradeForOrder(at("2024-02-12T14:30:00Z"), "AAA", trades)?.id).toBe("t2");
    expect(tradeForOrder(at("2024-03-04T14:30:00Z"), "AAA", trades)?.id).toBe("t3");
    expect(tradeForOrder(at("2024-01-05T14:30:00Z"), "BBB", trades)?.id).toBe("b1");
  });

  it("opens no trade when the time is outside every trade, unknown, or fits two", () => {
    expect(tradeForOrder(at("2024-01-20T14:30:00Z"), "AAA", trades)).toBeNull();
    expect(tradeForOrder({}, "AAA", trades)).toBeNull();
    const back = trade("t4", "2024-01-10T14:30:00Z", "2024-01-15T14:30:00Z");
    expect(tradeForOrder(at("2024-01-10T14:30:00Z"), "AAA", [first, back])).toBeNull();
  });

  it("never runs a closed trade with no exit on, and opens nothing when a partial exit leaves two trades", () => {
    const noExit = { ...trade("t5", "2024-04-01T14:30:00Z", null), exit_time: "", status: "CLOSED" as const };
    expect(tradeForOrder(at("2024-04-09T14:30:00Z"), "AAA", [noExit])).toBeNull();
    const partClosed = trade("p1", "2024-05-01T14:30:00Z", "2024-05-08T14:30:00Z");
    const partOpen = { ...trade("p2", "2024-05-01T14:30:00Z", null), status: "OPEN" as const };
    expect(tradeForOrder(at("2024-05-01T14:30:00Z"), "AAA", [partClosed, partOpen])).toBeNull();
    expect(tradeForOrder(at("2024-05-08T14:30:00Z"), "AAA", [partClosed, partOpen])).toBeNull();
    expect(tradeForOrder(at("2024-05-20T14:30:00Z"), "AAA", [partClosed, partOpen])?.id).toBe("p2");
  });

  it("matches lots that share one entry by the fill that closed each (run 4fdebd57, MRNA)", () => {
    const lot = (id: string, exit: string, exitPrice: number, quantity: number) => ({
      ...trade(id, "2026-09-03T13:30:00Z", exit),
      symbol: "MRNA",
      entry_price: 120.5,
      exit_price: exitPrice,
      quantity,
    });
    const lots = [
      lot("m1", "2026-09-11T13:30:00Z", 137.84, 4),
      lot("m2", "2026-09-14T13:30:00Z", 144.85, 6),
    ];
    const order = (iso: string, direction: string, fillPrice: number, quantity: number) => ({
      lastFillTime: iso,
      direction,
      fillPrice,
      quantity: direction === "sell" ? -quantity : quantity,
    });
    // Each sell opens the trade it closed, though both lie inside both lots' spans.
    expect(tradeForOrder(order("2026-09-11T13:30:00Z", "sell", 137.84, 4), "MRNA", lots)?.id).toBe("m1");
    expect(tradeForOrder(order("2026-09-14T13:30:00Z", "sell", 144.85, 6), "MRNA", lots)?.id).toBe("m2");
    // The one buy of 10 that opened both lots (4 + 6): all are its lots, so the earliest opens.
    expect(tradeForOrder(order("2026-09-03T13:30:00Z", "buy", 120.5, 10), "MRNA", lots)?.id).toBe("m1");
    // A fill whose quantity is one lot's opens that lot; one that fits neither a lot nor the sum, nothing.
    expect(tradeForOrder(order("2026-09-03T13:30:00Z", "buy", 120.5, 6), "MRNA", lots)?.id).toBe("m2");
    expect(tradeForOrder(order("2026-09-03T13:30:00Z", "buy", 120.5, 7), "MRNA", lots)).toBeNull();
    // One sell of 10 that closed both lots at once opens the earliest of them, not "no trade".
    const together = lots.map((l) => ({ ...l, exit_time: "2026-09-20T13:30:00Z", exit_price: 150 }));
    expect(tradeForOrder(order("2026-09-20T13:30:00Z", "sell", 150, 10), "MRNA", together)?.id).toBe("m1");
    // A fill at another price is not that trade's exit, and the span rule still finds no single trade.
    expect(tradeForOrder(order("2026-09-11T13:30:00Z", "sell", 130, 4), "MRNA", lots)).toBeNull();
  });

  it("closes a short trade with a buy and opens it with a sell", () => {
    const short = { ...trade("s1", "2024-06-03T13:30:00Z", "2024-06-10T13:30:00Z"), direction: "sell", entry_price: 50, exit_price: 45 };
    const sameEntry = { ...short, id: "s2", exit_time: "2024-06-12T13:30:00Z", exit_price: 44 };
    const at = (iso: string, direction: string, fillPrice: number) => ({ lastFillTime: iso, direction, fillPrice });
    expect(tradeForOrder(at("2024-06-10T13:30:00Z", "buy", 45), "AAA", [short, sameEntry])?.id).toBe("s1");
    expect(tradeForOrder(at("2024-06-12T13:30:00Z", "buy", 44), "AAA", [short, sameEntry])?.id).toBe("s2");
  });

  it("uses an order's fill time over the time it was placed", () => {
    expect(orderTimeMs({ time: "2024-01-02T21:00:00Z", lastFillTime: "2024-01-03T14:30:00Z" })).toBe(1704292200000);
    expect(tradeForOrder({ time: "2024-01-02T21:00:00Z", lastFillTime: "2024-01-03T14:30:00Z" }, "AAA", trades)?.id).toBe("t1");
  });

  it("reads the order time in seconds, milliseconds or ISO", () => {
    expect(orderTimeMs({ time: 1704292200 })).toBe(1704292200000);
    expect(orderTimeMs({ time: 1704292200000 })).toBe(1704292200000);
    expect(orderTimeMs({ time: "2024-01-03T14:30:00Z" })).toBe(1704292200000);
    expect(orderTimeMs({ time: 0 })).toBeNull();
  });
});

describe("the Orders table writes an order as the page writes values (#1003 step 4)", () => {
  it("writes a sell's date in words, its side in words, its shares without a minus, its fill price and its status", () => {
    const at = Date.UTC(2026, 10, 19, 15, 59) / 1000;
    expect(orderWords({ time: at, direction: "sell", quantity: -16, fillPrice: 195.934, status: "filled", symbolValue: "MRNA" })).toEqual({
      isoDay: "2026-11-19",
      day: "19 Nov 2026",
      dir: "sell",
      side: "Sell",
      shares: "16",
      fillPrice: "$195.93",
      status: "Filled",
      sym: "MRNA",
    });
  });

  it("splits the engine's PascalCase status into words", () => {
    expect(orderWords({ status: "PartiallyFilled" }).status).toBe("Partially filled");
    expect(orderWords({ status: "UpdateSubmitted" }).status).toBe("Update submitted");
  });

  it("writes what an order lacks as the missing mark", () => {
    expect(orderWords({})).toEqual({ isoDay: "—", day: "—", dir: "—", side: "—", shares: "—", fillPrice: "—", status: "—", sym: "—" });
  });
});
