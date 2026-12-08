import { render, screen } from "@testing-library/react";

import { OrderDetailsDialog, orderFacts, scrubberCandidates } from "./reportRecorded";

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
