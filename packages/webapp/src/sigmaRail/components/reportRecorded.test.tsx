import { render, screen } from "@testing-library/react";

import type { ClosedTradeItem } from "../types";
import { OrderDetailsDialog, orderFacts, orderTimeMs, scrubberCandidates, tradeForOrder } from "./reportRecorded";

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
      { label: "Direction", value: "BUY" },
      { label: "Status", value: "Filled" },
      { label: "Quantity", value: "10" },
      { label: "Fill price", value: "$12.50" },
      { label: "Fees", value: "$1.00" },
    ]);
    expect(orderFacts({}, "—", "—")).toEqual([]);
  });

  it("reads the order-events row's flat fee and filled quantity", () => {
    const facts = orderFacts({ status: "Filled", fillQuantity: 7, fillPrice: 3, orderFeeAmount: 0.35, orderFeeCurrency: "USD" }, "2024-01-02", "buy");
    expect(facts).toContainEqual({ label: "Filled quantity", value: "7" });
    expect(facts).toContainEqual({ label: "Fees", value: "$0.35" });
  });

  it("renders the order details without a trade's result", () => {
    render(<OrderDetailsDialog symbol="AAA" facts={orderFacts({ quantity: 5 }, "2024-01-02", "sell")} onClose={() => undefined} />);
    const dialog = screen.getByTestId("order-details");
    expect(dialog).toHaveTextContent("AAA order");
    expect(dialog).toHaveTextContent("2024-01-02");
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
