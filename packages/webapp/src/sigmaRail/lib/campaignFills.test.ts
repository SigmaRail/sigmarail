import {
  campaignFillsForSymbol,
  campaignHoldingSignRuns,
  campaignMarkSeries,
  campaignPerformance,
  campaignShareTotals,
  campaignSplitBasisKnown,
  tickerKey,
} from "./campaignFills";

describe("campaignFillsForSymbol", () => {
  it("labels NVDA test/add then time-stop and T1 from order_events fills", () => {
    const orders = [
      {
        symbolValue: "NVDA",
        time: 1707253200,
        status: "filled",
        direction: "buy",
        fillQuantity: 44,
        fillPrice: 68.223,
        quantity: 44,
      },
      {
        symbolValue: "NVDA",
        time: 1707858000,
        status: "filled",
        direction: "buy",
        fillQuantity: 24,
        fillPrice: 72.128,
        quantity: 24,
      },
      {
        symbolValue: "NVDA",
        time: 1708549200,
        status: "filled",
        direction: "sell",
        fillQuantity: -35,
        fillPrice: 68.006,
        quantity: -35,
      },
      {
        symbolValue: "NVDA",
        time: 1708722000,
        status: "filled",
        direction: "sell",
        fillQuantity: -7,
        fillPrice: 80.79,
        quantity: -7,
      },
      {
        symbolValue: "APP",
        time: 1707253200,
        status: "filled",
        direction: "buy",
        fillQuantity: 10,
        fillPrice: 50,
        quantity: 10,
      },
    ];
    const fills = campaignFillsForSymbol(orders, "NVDA 2T");
    expect(fills.map((f) => [f.date, f.kind, f.qty])).toEqual([
      ["2024-02-06", "test", 44],
      ["2024-02-13", "add", 24],
      ["2024-02-21", "time_stop", 35],
      ["2024-02-23", "t1", 7],
    ]);
    expect(fills[2]?.label).toContain("TIME-STOP");
    expect(fills[3]?.label).toContain("T1");
    expect(fills.map((f) => f.openAfter)).toEqual([44, 68, 33, 26]);
    expect(campaignShareTotals(fills)).toEqual({
      bought: 68,
      sold: 42,
      remaining: 26,
    });
  });

  it("treats a near-full sell as a stop and ignores unfilled orders", () => {
    const orders = [
      {
        symbol: { value: "AAPL" },
        lastFillTime: "2024-03-01T20:00:00Z",
        status: 3,
        quantity: 100,
        price: 180,
      },
      {
        symbol: { value: "AAPL" },
        lastFillTime: "2024-03-04T20:00:00Z",
        status: "submitted",
        quantity: -100,
        price: 170,
      },
      {
        symbol: { value: "AAPL" },
        lastFillTime: "2024-03-05T20:00:00Z",
        status: "Filled",
        quantity: -100,
        price: 171,
      },
    ];
    const fills = campaignFillsForSymbol(orders, "AAPL");
    expect(fills).toHaveLength(2);
    expect(fills[0]?.kind).toBe("test");
    expect(fills[1]?.kind).toBe("stop");
  });

  it("resets buyIndex to test when position returns to flat between campaigns", () => {
    const orders = [
      { symbolValue: "TSLA", time: "2024-01-02", status: "filled", direction: "buy", fillQuantity: 50, fillPrice: 200, quantity: 50 },
      { symbolValue: "TSLA", time: "2024-01-05", status: "filled", direction: "buy", fillQuantity: 25, fillPrice: 210, quantity: 25 },
      { symbolValue: "TSLA", time: "2024-01-10", status: "filled", direction: "sell", fillQuantity: -75, fillPrice: 220, quantity: -75 },
      // New campaign weeks later
      { symbolValue: "TSLA", time: "2024-02-01", status: "filled", direction: "buy", fillQuantity: 40, fillPrice: 190, quantity: 40 },
    ];
    const fills = campaignFillsForSymbol(orders, "TSLA");
    expect(fills).toHaveLength(4);
    expect(fills[0]?.kind).toBe("test");
    expect(fills[1]?.kind).toBe("add");
    expect(fills[2]?.kind).toBe("stop");
    expect(fills[3]?.kind).toBe("test");
  });

  it("normalizes Lean ticker suffixes", () => {
    expect(tickerKey("NVDA 2T")).toBe("NVDA");
    expect(tickerKey("AAPL")).toBe("AAPL");
  });
});

describe("campaignPerformance", () => {
  it("marks leftover COIN shares so total P&L matches cash + runner", () => {
    const orders = [
      { symbolValue: "COIN", time: "2024-02-27", status: "filled", direction: "buy", fillQuantity: 15, fillPrice: 199.22, quantity: 15 },
      { symbolValue: "COIN", time: "2024-02-29", status: "filled", direction: "buy", fillQuantity: 9, fillPrice: 203.56, quantity: 9 },
      { symbolValue: "COIN", time: "2024-03-05", status: "filled", direction: "sell", fillQuantity: -5, fillPrice: 230, quantity: -5 },
      { symbolValue: "COIN", time: "2024-03-11", status: "filled", direction: "sell", fillQuantity: -7, fillPrice: 270.085, quantity: -7 },
      { symbolValue: "COIN", time: "2024-03-26", status: "filled", direction: "sell", fillQuantity: -4, fillPrice: 280.12, quantity: -4 },
    ];
    const fills = campaignFillsForSymbol(orders, "COIN");
    const perf = campaignPerformance(fills, 265.12);
    expect(perf).not.toBeNull();
    expect(perf!.bought).toBe(24);
    expect(perf!.sold).toBe(16);
    expect(perf!.remaining).toBe(8);
    expect(perf!.avgEntry).toBeCloseTo(200.8475, 3);
    expect(perf!.totalPnl).toBeCloseTo(1461.695, 2);
    expect(perf!.returnPct).toBeCloseTo(1461.695 / 4820.34, 4);
    expect(perf!.realizedPnl).toBeGreaterThan(0);
    expect(perf!.unrealizedPnl).toBeGreaterThan(0);
  });
});

describe("campaignMarkSeries", () => {
  it("marks P&L at each close and stops after a flatten", () => {
    const fills = campaignFillsForSymbol(
      [
        {
          symbolValue: "XYZ",
          time: "2024-01-02",
          status: "filled",
          direction: "buy",
          fillQuantity: 10,
          fillPrice: 100,
          quantity: 10,
        },
        {
          symbolValue: "XYZ",
          time: "2024-01-04",
          status: "filled",
          direction: "sell",
          fillQuantity: -10,
          fillPrice: 108,
          quantity: -10,
        },
      ],
      "XYZ",
    );
    const marks = campaignMarkSeries(fills, [
      { date: "2024-01-01", close: 99 },
      { date: "2024-01-02", close: 98 },
      { date: "2024-01-03", close: 105 },
      { date: "2024-01-04", close: 110 },
      { date: "2024-01-05", close: 120 },
    ]);
    expect(marks.map((m) => [m.date, m.remaining, Math.round(m.totalPnl)])).toEqual([
      ["2024-01-02", 10, -20],
      ["2024-01-03", 10, 50],
      ["2024-01-04", 0, 80],
    ]);
    expect(campaignHoldingSignRuns(marks)).toEqual([
      { startDate: "2024-01-02", endDate: "2024-01-02", positive: false },
      { startDate: "2024-01-03", endDate: "2024-01-04", positive: true },
    ]);
  });

  it("turns green after a later rally even if an early clip was underwater", () => {
    const fills = campaignFillsForSymbol(
      [
        {
          symbolValue: "NVDA",
          time: "2024-02-06",
          status: "filled",
          direction: "buy",
          fillQuantity: 44,
          fillPrice: 68.223,
          quantity: 44,
        },
        {
          symbolValue: "NVDA",
          time: "2024-02-13",
          status: "filled",
          direction: "buy",
          fillQuantity: 24,
          fillPrice: 72.128,
          quantity: 24,
        },
        {
          symbolValue: "NVDA",
          time: "2024-02-21",
          status: "filled",
          direction: "sell",
          fillQuantity: -35,
          fillPrice: 68.006,
          quantity: -35,
        },
        {
          symbolValue: "NVDA",
          time: "2024-02-23",
          status: "filled",
          direction: "sell",
          fillQuantity: -7,
          fillPrice: 80.79,
          quantity: -7,
        },
      ],
      "NVDA",
    );
    const marks = campaignMarkSeries(fills, [
      { date: "2024-02-21", close: 67.47 },
      { date: "2024-03-08", close: 87.53 },
    ]);
    expect(marks[0]!.totalPnl).toBeLessThan(0);
    expect(marks[1]!.totalPnl).toBeGreaterThan(0);
    expect(marks[1]!.remaining).toBe(26);
    expect(campaignHoldingSignRuns(marks).map((r) => r.positive)).toEqual([
      false,
      true,
    ]);
  });
});

describe("a campaign whose symbol split (#1499)", () => {
  const fill = (date: string, quantity: number, price: number, symbol = "BBB") => ({
    symbolValue: symbol, time: date, status: "filled", direction: quantity > 0 ? "buy" : "sell",
    fillQuantity: quantity, fillPrice: price, quantity,
  });
  const twoForOne = [{ session: "2026-01-20", split_factor: 0.5 }];

  it("reads a $200 gain with nothing left for 100 bought at $40, a 2-for-1 split, 200 sold at $21", () => {
    const fills = campaignFillsForSymbol([fill("2026-01-05", 100, 40), fill("2026-02-02", -200, 21)], "BBB", twoForOne);
    // The rows stay as traded; the buy is 200 of the shares the run ended in.
    expect(fills.map((f) => [f.qty, f.price, f.shares, f.openAfter, f.kind])).toEqual([
      [100, 40, 200, 100, "test"],
      [200, 21, 200, 0, "stop"],
    ]);
    expect(campaignShareTotals(fills)).toEqual({ bought: 200, sold: 200, remaining: 0 });
    // $4,000 in over 200 shares is $20.00 a share; $4,200 out - $20 x 200 = $200; 200 / 4,000 = 5%.
    const perf = campaignPerformance(fills, 25)!;
    expect([perf.avgEntry, perf.realizedPnl, perf.unrealizedPnl, perf.totalPnl, perf.returnPct]).toEqual([20, 200, 0, 200, 0.05]);
  });

  it("splits average cost, realized and still-open gain correctly for shares bought after the split and held", () => {
    // 100 at $40, the split, 200 sold at $21, then 50 bought at $22 and held to a close of $25.
    const orders = [fill("2026-01-05", 100, 40), fill("2026-02-02", -200, 21), fill("2026-02-03", 50, 22)];
    const perf = campaignPerformance(campaignFillsForSymbol(orders, "BBB", twoForOne), 25)!;
    expect([perf.bought, perf.sold, perf.remaining, perf.cashIn, perf.cashOut]).toEqual([250, 200, 50, 5100, 4200]);
    // $5,100 / 250 = $20.40; 4,200 - 20.4 x 200 = $120; 50 x (25 - 20.4) = $230; total $350.
    expect(perf.avgEntry).toBeCloseTo(20.4, 10);
    expect(perf.realizedPnl).toBeCloseTo(120, 8);
    expect(perf.unrealizedPnl).toBeCloseTo(230, 8);
    expect(perf.totalPnl).toBeCloseTo(350, 8);
  });

  it("counts a reverse split: 1,000 bought at $1 are the 100 sold at $11", () => {
    const fills = campaignFillsForSymbol([fill("2026-01-05", 1000, 1), fill("2026-02-02", -100, 11)], "BBB",
      [{ session: "2026-01-20", split_factor: 10 }]);
    expect(fills.map((f) => [f.shares, f.openAfter])).toEqual([[100, 1000], [100, 0]]);
    const perf = campaignPerformance(fills, null)!;
    expect([perf.remaining, perf.avgEntry, perf.realizedPnl]).toEqual([0, 10, 100]);
  });

  it("leaves a fill on the split's own session as it traded: it is already in the new shares", () => {
    // 50 at $40 become 100; 100 more at $20 on the split's session; 100 sold at $21 leaves 100.
    const orders = [fill("2026-01-05", 50, 40), fill("2026-01-20", 100, 20), fill("2026-02-02", -100, 21)];
    const fills = campaignFillsForSymbol(orders, "BBB", twoForOne);
    expect(fills.map((f) => [f.shares, f.openAfter])).toEqual([[100, 50], [100, 200], [100, 100]]);
    expect(campaignShareTotals(fills)).toEqual({ bought: 200, sold: 100, remaining: 100 });
  });

  it("applies several splits in order, whatever order they are given in", () => {
    // 10 at $600; a 2-for-1 then a 3-for-1 make them 60; 60 sold at $105: $6,300 - $6,000 = $300.
    const splits = [{ session: "2026-02-10", split_factor: 1 / 3 }, { session: "2026-01-20", split_factor: 0.5 }];
    const fills = campaignFillsForSymbol([fill("2026-01-05", 10, 600), fill("2026-03-02", -60, 105)], "BBB", splits);
    expect(fills.map((f) => [f.shares, f.openAfter])).toEqual([[60, 10], [60, 0]]);
    const perf = campaignPerformance(fills, null)!;
    expect([perf.remaining, perf.avgEntry, perf.realizedPnl]).toEqual([0, 100, 300]);
  });

  it("keeps a part share a split leaves: 7 shares in a 3-for-2 are 10.5, and 4 sold leave 6.5", () => {
    const fills = campaignFillsForSymbol([fill("2026-01-05", 7, 30), fill("2026-02-02", -4, 21)], "BBB",
      [{ session: "2026-01-20", split_factor: 2 / 3 }]);
    expect(campaignShareTotals(fills)).toEqual({ bought: 10.5, sold: 4, remaining: 6.5 });
  });

  it("leaves nothing after a sale larger than the shares held", () => {
    const fills = campaignFillsForSymbol([fill("2026-01-05", 100, 40), fill("2026-02-02", -250, 21)], "BBB", twoForOne);
    expect(fills[1]!.openAfter).toBe(0);
    expect(campaignShareTotals(fills)).toEqual({ bought: 200, sold: 250, remaining: 0 });
  });

  it("can't put the fills on one basis without the run's record of splits, or with a later split of no recorded size", () => {
    const fills = campaignFillsForSymbol([fill("2026-01-05", 100, 40), fill("2026-02-02", -200, 21)], "BBB", null);
    expect(fills.map((f) => f.shares)).toEqual([100, 200]);
    expect(campaignSplitBasisKnown(fills, null)).toBe(false);
    expect(campaignSplitBasisKnown(fills, [{ session: "2026-01-20", split_factor: null }])).toBe(false);
    // A split before the symbol's first fill, or on its session, restates none of them.
    expect(campaignSplitBasisKnown(fills, [{ session: "2026-01-05", split_factor: null }])).toBe(true);
    expect(campaignSplitBasisKnown(fills, [])).toBe(true);
    expect(campaignSplitBasisKnown(fills, twoForOne)).toBe(true);
    // No fills: nothing to restate.
    expect(campaignSplitBasisKnown([], null)).toBe(true);
  });
});
