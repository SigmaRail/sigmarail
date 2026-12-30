import {
  barsInRun,
  barsOnBasis,
  campaignFillsForSymbol,
  campaignForSymbol,
  campaignHoldingSignRuns,
  campaignGainByBar,
  campaignMarkSeries,
  campaignPerformance,
  campaignShareTotals,
  partShareAtSplit,
  runLastSession,
  sameSharesOnBars,
  splitPriceFactor,
  tickerKey,
  tradeEntryFor,
} from "./campaignFills";
import { tradeEntryGapWords } from "./splitWords";

describe("campaignFillsForSymbol", () => {
  it("labels NVDA's buys and sales by side and shares, from order_events fills", () => {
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
      ["2024-02-06", "buy", 44],
      ["2024-02-13", "buy", 24],
      ["2024-02-21", "sell", 35],
      ["2024-02-23", "sell", 7],
    ]);
    // A sale's size says nothing of why it sold: 35 of 68 shares is no "time stop".
    expect(fills.map((f) => f.label)).toEqual(["BUY +44", "BUY +24", "SELL -35", "SELL -7"]);
    expect(fills.map((f) => f.openAfter)).toEqual([44, 68, 33, 26]);
    expect(campaignShareTotals(fills)).toEqual({
      bought: 68,
      sold: 42,
      remaining: 26,
    });
  });

  it("doesn't call a sale of every share a stop, and ignores unfilled orders", () => {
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
    expect(fills.map((f) => f.label)).toEqual(["BUY +100", "SELL -100"]);
  });

  it("calls a sale a stop only when its order carries the protective stop's tag (#1559)", () => {
    const row = (time: string, quantity: number, tag?: string) => ({
      symbolValue: "FOXA", time, status: "filled", direction: quantity > 0 ? "buy" : "sell", fillQuantity: quantity, fillPrice: 34, quantity, ...(tag ? { tag } : {}),
    });
    const orders = [
      // A buy that attached a stop is not the stop: its own order is tagged by its rule.
      row("2024-07-01", 574, "v3:e1"),
      // Every share sold by a rule's order: not a stop.
      row("2025-03-10", -574, "v3:e1"),
      row("2025-04-01", 100),
      // 40 of 100 sold by the protective stop's own order, then the rest with no tag recorded.
      row("2025-04-08", -40, "v3:attach_stop:7"),
      row("2025-04-09", -60),
    ];
    expect(campaignFillsForSymbol(orders, "FOXA").map((f) => [f.kind, f.label])).toEqual([
      ["buy", "BUY +574"],
      ["sell", "SELL -574"],
      ["buy", "BUY +100"],
      ["stop", "STOP -40"],
      ["sell", "SELL -60"],
    ]);
  });

  it("labels every buy the same, before and after the position returns to flat", () => {
    const orders = [
      { symbolValue: "TSLA", time: "2024-01-02", status: "filled", direction: "buy", fillQuantity: 50, fillPrice: 200, quantity: 50 },
      { symbolValue: "TSLA", time: "2024-01-05", status: "filled", direction: "buy", fillQuantity: 25, fillPrice: 210, quantity: 25 },
      { symbolValue: "TSLA", time: "2024-01-10", status: "filled", direction: "sell", fillQuantity: -75, fillPrice: 220, quantity: -75 },
      // New campaign weeks later
      { symbolValue: "TSLA", time: "2024-02-01", status: "filled", direction: "buy", fillQuantity: 40, fillPrice: 190, quantity: 40 },
    ];
    const fills = campaignFillsForSymbol(orders, "TSLA");
    expect(fills).toHaveLength(4);
    expect(fills.map((f) => f.label)).toEqual(["BUY +50", "BUY +25", "SELL -75", "BUY +40"]);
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
    // Sold for 5 x 230 + 7 x 270.085 + 4 x 280.12 = $4,161.075; held 8 x 265.12 = $2,120.96.
    expect(perf!.cashOut).toBeCloseTo(4161.075, 6);
    expect(perf!.held).toBeCloseTo(2120.96, 6);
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
  /** A recorded split: the factor on the price, the shares held after it, a part share's price. */
  const split = (session: string, split_factor: number | null, quantity_after: number | null, part_share_price: number | null = null) => ({
    session, split_factor, quantity_after, part_share_price,
  });
  const twoForOne = [split("2026-01-20", 0.5, 200)];
  const threeForTwo = [split("2026-01-20", 2 / 3, 10, 21)];

  it("pays each part share at its own split's shares and price: two 3-for-2 splits of 5 bought at $30", () => {
    // 5 are 7.5, recorded 7: half a share at $20. The 7 are 10.5, recorded 10: half a share at $14.
    const campaign = campaignForSymbol([fill("2026-01-05", 5, 30)], "BBB", [split("2026-01-20", 2 / 3, 7, 20), split("2026-02-20", 2 / 3, 10, 14)]);
    expect(campaign.basisKnown).toBe(true);
    // In the shares after the second split the first half share is 0.75: 11.25 in, 1.25 out.
    expect(campaign.partShares.map((part) => [part.date, part.qty, part.shares])).toEqual([["2026-01-20", 0.5, 0.75], ["2026-02-20", 0.5, 0.5]]);
    expect(campaignShareTotals(campaign.fills, campaign.partShares)).toEqual({ bought: 11.25, sold: 1.25, remaining: 10 });
    // Paid 0.5 x 20 + 0.5 x 14 = $17. $150 / 11.25 = $13.3333; held 10 x 15 = $150;
    // 17 + 150 - 150 = $17.
    const perf = campaignPerformance(campaign.fills, 15, campaign.partShares)!;
    expect(perf.cashOut).toBe(17);
    expect(perf.avgEntry).toBeCloseTo(13.333333, 6);
    expect(perf.held).toBe(150);
    expect(perf.totalPnl).toBeCloseTo(17, 8);
  });

  it("takes a part share off the gain-by-bar line in the campaign's own shares, whatever split came after", () => {
    // 7 at $30, a 3-for-2 recorded as 10 (half a share at $21), 10 sold at $22, then a 2-for-1
    // after the campaign closed. In the shares of its last fill the buy is 10.5.
    const campaign = campaignForSymbol(
      [fill("2026-01-05", 7, 30), fill("2026-02-02", -10, 22)],
      "BBB",
      [split("2026-01-20", 2 / 3, 10, 21), split("2026-03-20", 0.5, 0)],
    );
    expect([campaign.basisDay, campaign.partShares.map((part) => part.shares)]).toEqual(["2026-02-02", [0.5]]);
    const marks = campaignMarkSeries(
      campaign.fills,
      [{ date: "2026-01-05", close: 20 }, { date: "2026-01-20", close: 21 }, { date: "2026-02-02", close: 22 }],
      campaign.partShares,
    );
    // 10.5 x 20 - 210 = 0; 10.5 paid + 10 x 21 - 210 = 10.5; 10.5 + 220 - 210 = 20.5.
    expect(marks.map((m) => [m.date, m.remaining, m.totalPnl])).toEqual([
      ["2026-01-05", 10.5, 0],
      ["2026-01-20", 10, 10.5],
      ["2026-02-02", 0, 20.5],
    ]);
  });

  it("lists no split for one on the session of the campaign's first fill", () => {
    // The run held nothing at the split; the 100 bought that day are already in the new shares.
    const campaign = campaignForSymbol([fill("2026-01-20", 100, 21)], "BBB", [split("2026-01-20", 0.5, 0)]);
    expect([campaign.basisKnown, campaign.splits]).toEqual([true, []]);
    expect(campaign.fills.map((f) => [f.qty, f.shares])).toEqual([[100, 100]]);
  });

  it("keeps the box for a split of known size while flat, whose record has no count of shares", () => {
    // 100 at $40 sold at $44, a 2-for-1 with no count recorded, then 50 at $21 held: the first
    // 100 are 200 of the shares held now, so 250 in, 200 out, 50 left.
    const orders = [fill("2026-01-05", 100, 40), fill("2026-01-10", -100, 44), fill("2026-02-03", 50, 21)];
    const campaign = campaignForSymbol(orders, "BBB", [split("2026-01-20", 0.5, null)]);
    expect([campaign.basisKnown, campaign.basisDay]).toEqual([true, null]);
    expect(campaignShareTotals(campaign.fills)).toEqual({ bought: 250, sold: 200, remaining: 50 });
  });

  it("reads unknown for a split of no recorded size while flat, with fills on both sides of it", () => {
    // 100 at $40 sold at $44, a split of no recorded size, 50 at $21: 150 in would add shares of two kinds.
    const orders = [fill("2026-01-05", 100, 40), fill("2026-01-10", -100, 44), fill("2026-02-03", 50, 21)];
    const campaign = campaignForSymbol(orders, "BBB", [split("2026-01-20", null, null)]);
    expect([campaign.basisKnown, campaign.splits, campaign.unpricedPartShare]).toEqual([false, [], null]);
    // One before the campaign's first fill touches none of its shares.
    const later = campaignForSymbol([fill("2026-02-03", 50, 21)], "BBB", [split("2026-01-20", null, null)]);
    expect(later.basisKnown).toBe(true);
  });

  it("names the part share with no recorded price only when the shares match the record", () => {
    // 7 at $30 through a 3-for-2 are 10.5, recorded 10: half a share paid at a price not recorded.
    const campaign = campaignForSymbol([fill("2026-01-05", 7, 30)], "BBB", [split("2026-01-20", 2 / 3, 10)]);
    expect(campaign.basisKnown).toBe(false);
    expect([campaign.unpricedPartShare?.date, campaign.unpricedPartShare?.qty]).toEqual(["2026-01-20", 0.5]);
    // A later record the fills don't make (10 at 2-for-1 are 20, recorded 30): the shares don't match.
    const unmatched = campaignForSymbol([fill("2026-01-05", 7, 30)], "BBB", [split("2026-01-20", 2 / 3, 10), split("2026-02-20", 0.5, 30)]);
    expect([unmatched.basisKnown, unmatched.unpricedPartShare]).toEqual([false, null]);
  });

  it("names the oldest of several part shares with no recorded price", () => {
    // 5 at $30 through two 3-for-2 splits, recorded 7 then 10: half a share each, neither priced.
    const campaign = campaignForSymbol([fill("2026-01-05", 5, 30)], "BBB", [split("2026-01-20", 2 / 3, 7), split("2026-02-20", 2 / 3, 10)]);
    expect(campaign.partShares.map((part) => part.date)).toEqual(["2026-01-20", "2026-02-20"]);
    // The first is 0.5 in its own split's shares and 0.75 in the shares after the second.
    expect([campaign.unpricedPartShare?.date, campaign.unpricedPartShare?.qty, campaign.unpricedPartShare?.shares]).toEqual(["2026-01-20", 0.5, 0.75]);
  });

  it("counts the shares open from none again after a split paid out the whole holding", () => {
    // 5 and 5 at $1 through a 1-for-10 are one share, and the run recorded none: it was paid out.
    const orders = [fill("2026-01-05", 5, 1), fill("2026-01-06", 5, 1), fill("2026-02-03", 3, 11)];
    const campaign = campaignForSymbol(orders, "BBB", [split("2026-01-20", 10, 0, 10)]);
    expect(campaign.basisKnown).toBe(true);
    expect(campaign.fills.map((f) => [f.kind, f.openAfter])).toEqual([["buy", 5], ["buy", 10], ["buy", 3]]);
  });

  it("reads a $200 gain with nothing left for 100 bought at $40, a 2-for-1 split, 200 sold at $21", () => {
    const campaign = campaignForSymbol([fill("2026-01-05", 100, 40), fill("2026-02-02", -200, 21)], "BBB", twoForOne);
    const { fills } = campaign;
    // The rows stay as traded; the buy is 200 of the shares the campaign ended in.
    expect(fills.map((f) => [f.qty, f.price, f.shares, f.openAfter, f.kind])).toEqual([
      [100, 40, 200, 100, "buy"],
      [200, 21, 200, 0, "sell"],
    ]);
    expect([campaign.basisKnown, campaign.basisDay, campaign.partShares]).toEqual([true, "2026-02-02", []]);
    expect(campaign.splits).toEqual([{ date: "2026-01-20", quantityAfter: 200, partShare: null }]);
    expect(campaignShareTotals(fills)).toEqual({ bought: 200, sold: 200, remaining: 0 });
    // $4,000 in over 200 shares is $20.00 a share; $4,200 out - $4,000 = $200; 200 / 4,000 = 5%.
    const perf = campaignPerformance(fills, 25)!;
    expect([perf.avgEntry, perf.cashOut, perf.held, perf.totalPnl, perf.returnPct]).toEqual([20, 4200, 0, 200, 0.05]);
  });

  it("gives the average buy price, sales and shares held for shares bought after the split and held", () => {
    // 100 at $40, the split, 200 sold at $21, then 50 bought at $22 and held to a close of $25.
    const orders = [fill("2026-01-05", 100, 40), fill("2026-02-02", -200, 21), fill("2026-02-03", 50, 22)];
    const perf = campaignPerformance(campaignFillsForSymbol(orders, "BBB", twoForOne), 25)!;
    expect([perf.bought, perf.sold, perf.remaining, perf.cashIn, perf.cashOut]).toEqual([250, 200, 50, 5100, 4200]);
    // $5,100 / 250 = $20.40; held 50 x 25 = $1,250; 4,200 + 1,250 - 5,100 = $350.
    expect(perf.avgEntry).toBeCloseTo(20.4, 10);
    expect([perf.held, perf.totalPnl]).toEqual([1250, 350]);
  });

  it("counts a reverse split: 1,000 bought at $1 are the 100 sold at $11", () => {
    const fills = campaignFillsForSymbol([fill("2026-01-05", 1000, 1), fill("2026-02-02", -100, 11)], "BBB",
      [split("2026-01-20", 10, 100)]);
    expect(fills.map((f) => [f.shares, f.openAfter])).toEqual([[100, 1000], [100, 0]]);
    const perf = campaignPerformance(fills, null)!;
    expect([perf.remaining, perf.avgEntry, perf.totalPnl]).toEqual([0, 10, 100]);
  });

  it("applies the split before a fill on its own session: the recorded 100 are the 50 held, not the 100 bought that day", () => {
    // 50 at $40 become 100; 100 more at $20 on the split's session; 100 sold at $21 leaves 100.
    const orders = [fill("2026-01-05", 50, 40), fill("2026-01-20", 100, 20), fill("2026-02-02", -100, 21)];
    const campaign = campaignForSymbol(orders, "BBB", [split("2026-01-20", 0.5, 100)]);
    expect(campaign.basisKnown).toBe(true);
    expect(campaign.fills.map((f) => [f.shares, f.openAfter])).toEqual([[100, 50], [100, 200], [100, 100]]);
    expect(campaignShareTotals(campaign.fills)).toEqual({ bought: 200, sold: 100, remaining: 100 });
  });

  it("applies several splits in order, whatever order they are given in", () => {
    // 10 at $600; a 2-for-1 then a 3-for-1 make them 20, then 60; 60 sold at $105: $6,300 - $6,000 = $300.
    const splits = [split("2026-02-10", 1 / 3, 60), split("2026-01-20", 0.5, 20)];
    const campaign = campaignForSymbol([fill("2026-01-05", 10, 600), fill("2026-03-02", -60, 105)], "BBB", splits);
    expect(campaign.fills.map((f) => [f.shares, f.openAfter])).toEqual([[60, 10], [60, 0]]);
    expect(campaign.splits.map((s) => [s.date, s.quantityAfter])).toEqual([["2026-01-20", 20], ["2026-02-10", 60]]);
    const perf = campaignPerformance(campaign.fills, null)!;
    expect([perf.remaining, perf.avgEntry, perf.totalPnl]).toEqual([0, 100, 300]);
  });

  it("pays out the half share a 3-for-2 leaves of 7 shares: the 10 then sold close the campaign", () => {
    // 7 at $30 are 10.5; the run held 10 and was paid 0.5 x $21.00 = $10.50.
    const campaign = campaignForSymbol([fill("2026-01-05", 7, 30), fill("2026-02-02", -10, 21)], "BBB", threeForTwo);
    const part = { date: "2026-01-20", qty: 0.5, price: 21, shares: 0.5 };
    expect(campaign.partShares).toEqual([part]);
    expect(campaign.splits).toEqual([{ date: "2026-01-20", quantityAfter: 10, partShare: part }]);
    expect(campaign.fills.map((f) => [f.shares, f.openAfter, f.kind])).toEqual([[10.5, 7, "buy"], [10, 0, "sell"]]);
    expect(campaignShareTotals(campaign.fills, campaign.partShares)).toEqual({ bought: 10.5, sold: 10.5, remaining: 0 });
    // $210 in over 10.5 shares is $20.00; out 210 + 10.50 = $220.50; 220.50 - 210 = $10.50, 5%.
    const perf = campaignPerformance(campaign.fills, 25, campaign.partShares)!;
    expect([perf.avgEntry, perf.cashOut, perf.held, perf.totalPnl, perf.returnPct])
      .toEqual([20, 220.5, 0, 10.5, 0.05]);
  });

  it("holds only the shares bought again after that: 10 left, no part share among them", () => {
    const orders = [fill("2026-01-05", 7, 30), fill("2026-02-02", -10, 21), fill("2026-02-03", 10, 22)];
    const campaign = campaignForSymbol(orders, "BBB", threeForTwo);
    expect(campaign.fills.map((f) => [f.openAfter, f.kind])).toEqual([[7, "buy"], [0, "sell"], [10, "buy"]]);
    expect(campaignShareTotals(campaign.fills, campaign.partShares)).toEqual({ bought: 20.5, sold: 10.5, remaining: 10 });
    // In 210 + 220 = $430; out $220.50; 10 left at $25.00: 220.50 + 250 - 430 = $40.50.
    const perf = campaignPerformance(campaign.fills, 25, campaign.partShares)!;
    expect([perf.cashIn, perf.cashOut, perf.remaining]).toEqual([430, 220.5, 10]);
    expect(perf.totalPnl).toBeCloseTo(40.5, 8);
  });

  it("pays out the half share a 1-for-10 leaves of 105 shares", () => {
    // 105 at $1.00 are 10.5 at $10.00; the run held 10 and was paid 0.5 x $10.00 = $5.00: no gain.
    const campaign = campaignForSymbol([fill("2026-01-05", 105, 1)], "BBB", [split("2026-01-20", 10, 10, 10)]);
    expect(campaign.partShares.map((p) => [p.qty, p.price])).toEqual([[0.5, 10]]);
    expect(campaign.fills.map((f) => [f.shares, f.openAfter])).toEqual([[10.5, 105]]);
    expect(campaign.splits.map((s) => [s.date, s.quantityAfter])).toEqual([["2026-01-20", 10]]);
    const perf = campaignPerformance(campaign.fills, 12, campaign.partShares)!;
    // 10 left at $12.00 are $120.00; 5 + 120 - 105 = $20.00.
    expect([perf.bought, perf.sold, perf.remaining, perf.avgEntry, perf.held, perf.totalPnl]).toEqual([10.5, 0.5, 10, 10, 120, 20]);
  });

  it("takes one part share from the whole holding, not one from each buy", () => {
    // 3 and 4 shares in a 3-for-2 are 4.5 and 6: 10.5 together, of which the run held 10.
    const orders = [fill("2026-01-05", 3, 40), fill("2026-01-06", 4, 39)];
    const campaign = campaignForSymbol(orders, "BBB", [split("2026-01-20", 2 / 3, 10, 26)]);
    expect(campaign.partShares.map((p) => [p.date, p.qty, p.price])).toEqual([["2026-01-20", 0.5, 26]]);
    expect(campaignShareTotals(campaign.fills, campaign.partShares)).toEqual({ bought: 10.5, sold: 0.5, remaining: 10 });
  });

  it("takes the count the run recorded when its factor is inexact: a whole share is a part share", () => {
    // 100 shares at a factor of 0.33333333333333337 are 299.99999999999994; the run recorded 299.
    const inexact = campaignForSymbol([fill("2026-01-05", 100, 40)], "BBB", [split("2026-01-20", 0.33333333333333337, 299, 13.33)]);
    expect(inexact.basisKnown).toBe(true);
    expect(inexact.partShares.map((p) => [p.qty, p.price])).toEqual([[1, 13.33]]);
    expect(campaignShareTotals(inexact.fills, inexact.partShares)).toEqual({ bought: 300, sold: 1, remaining: 299 });
    // As stored: 3 shares at 38-for-1 are 114, and the run recorded 113.
    expect(partShareAtSplit(3 / (1 / 38), 113)).toBe(1);
    const stored = campaignForSymbol([fill("2026-01-05", 3, 380)], "BBB", [split("2026-01-20", 1 / 38, 113, 10)]);
    expect([stored.basisKnown, stored.partShares.map((p) => p.qty)]).toEqual([true, [1]]);
    expect(campaignShareTotals(stored.fills, stored.partShares)).toEqual({ bought: 114, sold: 1, remaining: 113 });
  });

  it("reads the part share a split leaves, and no count where the record disagrees", () => {
    expect(partShareAtSplit(200, 200)).toBe(0);
    expect(partShareAtSplit(10.5, 10)).toBe(0.5);
    expect(partShareAtSplit(200, 199)).toBe(1);
    expect(partShareAtSplit(60.00000000000001, 60)).toBe(0);
    // More shares than the fills make, more than one share fewer, or no recorded count.
    expect(partShareAtSplit(200, 201)).toBeNull();
    expect(partShareAtSplit(200, 198)).toBeNull();
    expect(partShareAtSplit(200, 198.9)).toBeNull();
    expect(partShareAtSplit(200, null)).toBeNull();
  });

  it.each([[201], [198], [null]])("can't put the fills on one basis when 100 shares in a 2-for-1 were recorded as %s", (after) => {
    const campaign = campaignForSymbol([fill("2026-01-05", 100, 40), fill("2026-02-02", -200, 21)], "BBB", [split("2026-01-20", 0.5, after)]);
    expect([campaign.basisKnown, campaign.splits]).toEqual([false, []]);
  });

  it("can't put the fills on one basis when a part share was paid at a price the run didn't record", () => {
    const orders = [fill("2026-01-05", 7, 30)];
    expect(campaignForSymbol(orders, "BBB", [split("2026-01-20", 2 / 3, 10, null)]).basisKnown).toBe(false);
    expect(campaignForSymbol(orders, "BBB", threeForTwo).basisKnown).toBe(true);
  });

  it("leaves a campaign that ended before a later split as it traded", () => {
    // 100 bought at $40 and sold at $50: $1,000. The 2-for-1 a week later touched none of it.
    const campaign = campaignForSymbol([fill("2026-01-05", 100, 40), fill("2026-01-12", -100, 50)], "BBB", [split("2026-01-20", 0.5, 0)]);
    expect(campaign.fills.map((f) => f.shares)).toEqual([100, 100]);
    expect([campaign.basisKnown, campaign.basisDay, campaign.splits]).toEqual([true, "2026-01-12", []]);
    const perf = campaignPerformance(campaign.fills, null)!;
    expect([perf.bought, perf.sold, perf.remaining, perf.avgEntry, perf.totalPnl]).toEqual([100, 100, 0, 40, 1000]);
  });

  it("carries shares still open through a split after the last fill, and lists a split on the closing fill's session", () => {
    const open = campaignForSymbol([fill("2026-01-05", 100, 40)], "BBB", twoForOne);
    expect(open.fills.map((f) => [f.shares, f.openAfter])).toEqual([[200, 100]]);
    expect(open.splits.map((s) => s.date)).toEqual(["2026-01-20"]);
    expect(campaignShareTotals(open.fills)).toEqual({ bought: 200, sold: 0, remaining: 200 });
    const closedThatDay = campaignForSymbol([fill("2026-01-05", 100, 40), fill("2026-01-20", -200, 21)], "BBB", twoForOne);
    expect(closedThatDay.splits.map((s) => s.date)).toEqual(["2026-01-20"]);
    expect(closedThatDay.fills.map((f) => f.shares)).toEqual([200, 200]);
  });

  it("marks each bar in the campaign's shares, as its box counts them", () => {
    // The bars are in the shares after the split: 100 at $40 are 200 at $20.00 against a close of $20.50.
    const campaign = campaignForSymbol([fill("2026-01-05", 100, 40), fill("2026-02-02", -200, 21)], "BBB", twoForOne);
    const marks = campaignMarkSeries(campaign.fills, [
      { date: "2026-01-06", close: 20.5 }, { date: "2026-02-02", close: 21 }, { date: "2026-02-03", close: 30 },
    ], campaign.partShares);
    // 200 x 20.50 - 4,000 = $100, 2.5%; then sold: 4,200 - 4,000 = $200, 5%; nothing after the campaign.
    expect(marks.map((m) => [m.date, m.remaining, m.totalPnl, m.returnPct])).toEqual([
      ["2026-01-06", 200, 100, 2.5], ["2026-02-02", 0, 200, 5],
    ]);
    // A campaign that ended before the split is marked in the 100 shares it held: 100 x 41 - 4,000.
    const earlier = campaignForSymbol([fill("2026-01-05", 100, 40), fill("2026-01-12", -100, 50)], "BBB", [split("2026-01-20", 0.5, 0)]);
    expect(campaignMarkSeries(earlier.fills, [{ date: "2026-01-06", close: 41 }]).map((m) => [m.remaining, m.totalPnl])).toEqual([[100, 100]]);
  });

  it("keeps the last sale's gain on flat bars in the gain by bar, and leaves them out of the marks", () => {
    // 40 at $50 sold at $70 on a day with no bar: $800, 40%; then 20 at $60, closing at $65: 2,800 + 1,300 - 3,200 = $900.
    const fills = campaignFillsForSymbol([fill("2026-01-05", 40, 50), fill("2026-01-07", -40, 70), fill("2026-01-12", 20, 60)], "BBB");
    const bars = [
      { date: "2026-01-02", close: 48 }, { date: "2026-01-06", close: 55 }, { date: "2026-01-08", close: 90 },
      { date: "2026-01-09", close: 10 }, { date: "2026-01-12", close: 65 },
    ];
    expect(campaignGainByBar(fills, bars).map((m) => [m.date, m.remaining, m.totalPnl, m.returnPct])).toEqual([
      ["2026-01-06", 40, 200, 10], ["2026-01-08", 0, 800, 40], ["2026-01-09", 0, 800, 40], ["2026-01-12", 20, 900, 28.125],
    ]);
    expect(campaignMarkSeries(fills, bars).map((m) => m.date)).toEqual(["2026-01-06", "2026-01-12"]);
  });

  it("has no value held, gain or return for shares left with no last close", () => {
    const perf = campaignPerformance(campaignFillsForSymbol([fill("2026-01-05", 40, 50)], "BBB"), null)!;
    expect([perf.remaining, perf.held, perf.totalPnl, perf.returnPct]).toEqual([40, null, null, null]);
  });

  it("takes a part share out of the marks at its split, with the cash it paid", () => {
    const campaign = campaignForSymbol([fill("2026-01-05", 7, 30)], "BBB", threeForTwo);
    const marks = campaignMarkSeries(campaign.fills, [{ date: "2026-01-06", close: 20 }, { date: "2026-01-20", close: 21 }], campaign.partShares);
    // 10.5 x 20 - 210 = $0; then 10 x 21 + 10.50 - 210 = $10.50, 5%.
    expect(marks.map((m) => [m.remaining, m.totalPnl, m.returnPct])).toEqual([[10.5, 0, 0], [10, 10.5, 5]]);
  });

  it("dates a fill by when it filled, not when its order was placed", () => {
    // Placed on 5 Jan, filled on 21 Jan, the day after the split: the 100 are already the new shares.
    const order = { ...fill("2026-01-05", 100, 20), lastFillTime: "2026-01-21T14:30:00Z" };
    const campaign = campaignForSymbol([order], "BBB", [split("2026-01-20", 0.5, 0)]);
    expect(campaign.fills.map((f) => [f.date, f.shares])).toEqual([["2026-01-21", 100]]);
    expect(campaign.splits).toEqual([]);
  });

  it("leaves nothing after a sale larger than the shares held", () => {
    const fills = campaignFillsForSymbol([fill("2026-01-05", 100, 40), fill("2026-02-02", -250, 21)], "BBB", twoForOne);
    expect(fills[1]!.openAfter).toBe(0);
    expect(campaignShareTotals(fills)).toEqual({ bought: 200, sold: 250, remaining: 0 });
  });

  it("can't put the fills on one basis without the run's record of splits, or with a split of no recorded size", () => {
    const orders = [fill("2026-01-05", 100, 40), fill("2026-02-02", -200, 21)];
    const known = (splits: Parameters<typeof campaignForSymbol>[2]) => campaignForSymbol(orders, "BBB", splits).basisKnown;
    expect(campaignForSymbol(orders, "BBB", null).fills.map((f) => f.shares)).toEqual([100, 200]);
    expect(known(null)).toBe(false);
    expect(known([split("2026-01-20", null, 200)])).toBe(false);
    // A split before the symbol's first fill, or on its session, restates none of them.
    expect(known([split("2026-01-05", null, null)])).toBe(true);
    expect(known([])).toBe(true);
    expect(known(twoForOne)).toBe(true);
    // A split of no recorded size after the campaign closed touches none of its shares.
    expect(known([...twoForOne, split("2026-03-01", null, 0)])).toBe(true);
    // No fills: nothing to restate.
    expect(campaignForSymbol([], "BBB", null).basisKnown).toBe(true);
  });
});

describe("barsOnBasis (#1499)", () => {
  /** A bar as served: every price adjusted for later splits, and the close as it traded. */
  const bar = (date: string, close: number, closeunadj: number | null) => ({
    date, open: close - 1, high: close + 2, low: close - 2, close, volume: 1000, closeunadj,
  });
  const split = (session: string, split_factor: number | null) => ({ session, split_factor, quantity_after: null, part_share_price: null });
  const period = { from: "2026-01-05", to: "2026-02-02", through: "2026-02-02" };
  const closes = (bars: Array<{ close: number }>) => bars.map((b) => b.close);

  it("undoes a 2-for-1 that came after the run, on every bar and its volume", () => {
    // As stored for AFL: 12.52 adjusted is 25.04 as traded, and 14.72 is 29.44.
    const served = [bar("2026-01-02", 12, 24), bar("2026-01-05", 12.52, 25.04), bar("2026-02-02", 14.72, 29.44), bar("2026-02-10", 30, 30)];
    const { bars, onBasis } = barsOnBasis(served, { ...period, splits: [] });
    expect(onBasis).toBe(true);
    expect(bars[1]).toEqual({ date: "2026-01-05", open: 23.04, high: 29.04, low: 21.04, close: 25.04, volume: 500, closeunadj: 25.04 });
    // The bar after the split keeps the campaign's shares: 30 for a new share is 60 for an old one.
    expect(closes(bars)).toEqual([24, 25.04, 29.44, 60]);
  });

  it("undoes a 1-for-10 reverse split that came after the run", () => {
    // As stored for ODP: 192 adjusted is 19.20 as traded.
    const { bars } = barsOnBasis([bar("2026-01-05", 192, 19.2)], { ...period, splits: [] });
    expect(bars[0]!.close).toBeCloseTo(19.2, 10);
    expect(bars[0]!.volume).toBeCloseTo(10000, 8);
  });

  it("carries a recorded split inside the campaign, with or without another after the run", () => {
    const splits = [split("2026-01-20", 0.5)];
    // $41 before the 2-for-1 is $20.50 in the shares after it.
    const served = [bar("2026-01-05", 20.5, 41), bar("2026-01-20", 20, 20), bar("2026-02-02", 21, 21)];
    const alone = barsOnBasis(served, { ...period, splits });
    expect(closes(alone.bars)).toEqual([20.5, 20, 21]);
    // A later 2-for-1 halves what is served and changes nothing here.
    const halved = [bar("2026-01-05", 10.25, 41), bar("2026-01-20", 10, 20), bar("2026-02-02", 10.5, 21)];
    expect(closes(barsOnBasis(halved, { ...period, splits }).bars)).toEqual([20.5, 20, 21]);
  });

  it("leaves bars with no later split as served", () => {
    const served = [bar("2026-01-02", 40, 40), bar("2026-01-05", 41, 41), bar("2026-02-10", 45, 45)];
    expect(barsOnBasis(served, { ...period, splits: [] })).toEqual({ bars: served, onBasis: true });
  });

  it("gives a bar with no as-traded close the scale of the bar before it", () => {
    const served = [bar("2026-01-05", 20, 40), bar("2026-01-06", 21, null), bar("2026-02-02", 25, 50)];
    expect(closes(barsOnBasis(served, { ...period, splits: [] }).bars)).toEqual([40, 42, 50]);
  });

  it("can't be known without the run's splits, a split's size or an as-traded close, and draws the bars as traded", () => {
    const served = [bar("2026-01-05", 20, 40), bar("2026-02-02", 25, 25)];
    for (const splits of [null, [split("2026-01-20", null)]]) {
      const { bars, onBasis } = barsOnBasis(served, { ...period, splits });
      expect([onBasis, closes(bars)]).toEqual([false, [40, 25]]);
    }
    const none = [bar("2026-01-05", 20, null)];
    expect(barsOnBasis(none, { ...period, splits: [] })).toEqual({ bars: none, onBasis: false });
    // A split of no recorded size after the campaign's basis day touches nothing.
    expect(barsOnBasis(served, { ...period, splits: [split("2026-02-03", null)] }).onBasis).toBe(true);
  });

  it("multiplies a price by the splits after its day and up to the basis day", () => {
    const splits = [split("2026-01-20", 0.5), split("2026-02-10", 10)];
    expect(splitPriceFactor(splits, "2026-01-05", "2026-02-02")).toBe(0.5);
    expect(splitPriceFactor(splits, "2026-01-05", null)).toBe(5);
    expect(splitPriceFactor(splits, "2026-01-20", "2026-02-02")).toBe(1);
  });

  it("keeps each bar's own as-traded close when they were adjusted for more than splits", () => {
    // A spin-off adjusted the closes before 20 Jan by 0.8: $40 and $42 are stored as $32 and $33.60.
    const served = [bar("2026-01-05", 32, 40), bar("2026-01-12", 33.6, 42), bar("2026-01-20", 35, 35), bar("2026-02-02", 36, 36)];
    expect(closes(barsOnBasis(served, { ...period, splits: [] }).bars)).toEqual([40, 42, 35, 36]);
  });

  it("knows two days hold the same shares only from the prices' own adjustments", () => {
    const served = [bar("2026-01-05", 20, 40), bar("2026-01-06", 10.004, 20), bar("2026-01-20", 21, 21), bar("2026-02-02", 22, null)];
    expect(sameSharesOnBars(served, "2026-01-05", "2026-01-06")).toBe(true);
    expect(sameSharesOnBars(served, "2026-01-05", "2026-01-20")).toBe(false);
    // 18 Jan has no bar: it is read at 6 Jan's.
    expect(sameSharesOnBars(served, "2026-01-05", "2026-01-18")).toBe(true);
    expect(sameSharesOnBars(served, "2026-01-20", "2026-02-02")).toBe(false);
    expect(sameSharesOnBars(served, "2026-01-02", "2026-01-05")).toBe(false);
    // After the last bar a split wouldn't show, so nothing is known.
    expect(sameSharesOnBars(served.slice(0, 2), "2026-01-05", "2026-01-06")).toBe(true);
    expect(sameSharesOnBars(served.slice(0, 2), "2026-01-05", "2026-03-06")).toBe(false);
  });
});

describe("the run's last session (#1593)", () => {
  const bars = [{ date: "2026-06-29", close: 98 }, { date: "2026-06-30", close: 100 }, { date: "2026-07-01", close: 80 }];

  it("ends the bars at the run's last session, whose bar takes the close the run recorded", () => {
    expect(barsInRun(bars, "2026-06-30", 101)).toEqual([{ date: "2026-06-29", close: 98 }, { date: "2026-06-30", close: 101 }]);
    // No close recorded that session: its bar keeps its own.
    expect(barsInRun(bars, "2026-06-30", null)).toEqual([{ date: "2026-06-29", close: 98 }, { date: "2026-06-30", close: 100 }]);
  });

  it("is the last session of the report's record or of its index, never the end asked for the run", () => {
    // The end asked for can be after the last session, so it doesn't stand in for one.
    const report = { period: { start: "2026-01-02", end: "2026-07-04" } };
    expect(runLastSession({ ...report, v3_sessions: { sessions: [{ session: "2026-06-30" }, { session: "2026-06-29" }] } })).toBe("2026-06-30");
    expect(runLastSession({ ...report, v3_sessions: { inline: false, last_session: "2026-06-30" } })).toBe("2026-06-30");
    expect(runLastSession({ ...report, v3_sessions: null })).toBeNull();
    expect(runLastSession(report)).toBeNull();
  });
});

describe("the trade a row belongs to (#1559)", () => {
  const fill = (day: string, shares: number, more: object = {}) => ({
    symbolValue: "FOXA",
    status: "filled",
    time: Date.parse(`${day}T14:30:00Z`) / 1000,
    fillQuantity: shares,
    fillPrice: 30,
    ...more,
  });
  const split = (session: string, split_factor: number | null, quantity_after: number | null) => ({
    session,
    split_factor,
    quantity_after,
    part_share_price: null,
  });
  const entry = (orders: unknown[], entry_time: string, splits: Parameters<typeof campaignForSymbol>[2] = [], id = "t1") =>
    tradeEntryFor(campaignForSymbol(orders, "FOXA", splits), { id, entry_time });
  const certain = (session: string) => ({ session, dayCertain: true });

  const twoTrades = [
    fill("2024-07-01", 100),
    fill("2024-08-05", 50),
    fill("2024-09-03", -150),
    fill("2024-10-01", 80),
    fill("2024-11-04", 20),
  ];

  it("explains a lot added later by the trade it was added to, and a second trade by its own first buy", () => {
    expect(entry(twoTrades, "2024-07-01")).toEqual(certain("2024-07-01"));
    expect(entry(twoTrades, "2024-08-05")).toEqual(certain("2024-07-01"));
    expect(entry(twoTrades, "2024-10-01")).toEqual(certain("2024-10-01"));
    expect(entry(twoTrades, "2024-11-04")).toEqual(certain("2024-10-01"));
  });

  it("never lends a row an earlier trade when its own buy is not in the orders", () => {
    expect(entry(twoTrades, "2024-08-06")).toEqual({ gap: "no_first_buy" });
    expect(entry([], "2024-07-01")).toEqual({ gap: "no_first_buy" });
  });

  it("dates an opening order filled over two sessions by its first fill", () => {
    const orders = [
      fill("2024-07-01", 60, { orderId: 1, status: "partiallyFilled" }),
      fill("2024-07-02", 40, { orderId: 1 }),
      fill("2024-08-05", 50, { orderId: 2 }),
    ];
    expect(entry(orders, "2024-07-01")).toEqual(certain("2024-07-01"));
    expect(entry(orders, "2024-07-02")).toEqual(certain("2024-07-01"));
    expect(entry(orders, "2024-08-05")).toEqual(certain("2024-07-01"));
  });

  it("says the day isn't certain for an opening order kept as one row with only its last fill's time", () => {
    const kept = (placed: string, lastFill: string, quantity: number) => ({
      symbol: { value: "FOXA" }, status: 3, time: `${placed}T20:00:00Z`, lastFillTime: `${lastFill}T14:30:00Z`, quantity, price: 30,
    });
    const orders = [kept("2024-07-01", "2024-07-02", 100), kept("2024-08-05", "2024-08-05", 50)];
    expect(entry(orders, "2024-07-01")).toEqual({ gap: "no_first_buy" });
    expect(entry(orders, "2024-08-05")).toEqual({ session: "2024-07-02", dayCertain: false });
    expect(entry([kept("2024-07-02", "2024-07-02", 100)], "2024-07-02")).toEqual(certain("2024-07-02"));
  });

  it("follows the shares through a split the run recorded", () => {
    // 100 shares become 200 at a 2-for-1; selling 200 ends the trade, so the next buy opens another.
    const orders = [fill("2024-07-01", 100), fill("2024-09-03", -200), fill("2024-10-01", 80)];
    expect(entry(orders, "2024-10-01", [split("2024-08-01", 0.5, 200)])).toEqual(certain("2024-10-01"));
  });

  it("explains a trade whose part share has no recorded price", () => {
    // 101 shares at a 1-for-10 leave 10 held and 0.1 of a share paid out.
    const orders = [fill("2024-07-01", 101), fill("2024-09-03", 5)];
    expect(entry(orders, "2024-09-03", [split("2024-08-01", 10, 10)])).toEqual(certain("2024-07-01"));
  });

  it("can't tell the trade after a split whose shares don't match, nor after a sale of more than is held", () => {
    const unmatched = [split("2024-08-01", 0.5, 150)];
    const orders = [fill("2024-07-01", 100), fill("2024-09-03", 10)];
    expect(entry(orders, "2024-07-01", unmatched)).toEqual(certain("2024-07-01"));
    expect(entry(orders, "2024-09-03", unmatched)).toEqual({ gap: "shares_not_matched" });
    expect(entry(orders, "2024-09-03", [split("2024-08-01", null, 200)])).toEqual({ gap: "shares_not_matched" });
    expect(entry([fill("2024-07-01", 100), fill("2024-08-01", -120), fill("2024-09-03", 10)], "2024-09-03")).toEqual({
      gap: "shares_not_matched",
    });
  });

  it("with no record of splits knows only the first buy's own session", () => {
    expect(entry(twoTrades, "2024-07-01", null)).toEqual(certain("2024-07-01"));
    expect(entry(twoTrades, "2024-08-05", null)).toEqual({ gap: "no_split_record" });
    expect(entry(twoTrades, "2024-10-01", null)).toEqual({ gap: "no_split_record" });
  });

  /** A fill at a time of day, as an order event. */
  const at = (time: string, shares: number, orderId?: number) => ({
    symbolValue: "FOXA", status: "filled", time: Date.parse(`${time}Z`) / 1000, fillQuantity: shares, fillPrice: 30, orderId,
  });
  /** An order kept as one row, placed and last filled at these times. */
  const stored = (placed: string | null, lastFill: string, quantity: number, id: number) => ({
    id, symbol: { value: "FOXA" }, status: 3, time: placed, lastFillTime: lastFill, quantity, price: 30,
  });

  describe("two buys on the row's date", () => {
    // 100 bought 1 July; on 1 August 50 are added, all 150 stopped out, and 80 bought again.
    const soldAndRebought = [
      at("2024-07-01T14:30:00", 100, 1),
      at("2024-08-01T14:30:00", 50, 2),
      at("2024-08-01T15:00:00", -150, 3),
      at("2024-08-01T16:00:00", 80, 4),
      at("2024-08-05T14:30:00", 20, 5),
    ];
    const several = { gap: "several_trades", session: "2024-08-01" };

    it("tells them apart by the moment the row's shares were bought", () => {
      expect(entry(soldAndRebought, "2024-08-01T14:30:00Z")).toEqual(certain("2024-07-01"));
      expect(entry(soldAndRebought, "2024-08-01T16:00:00+00:00")).toEqual(certain("2024-08-01"));
    });

    it("can't tell when the row has no time, or one that is no buy's", () => {
      expect(entry(soldAndRebought, "2024-08-01")).toEqual(several);
      expect(entry(soldAndRebought, "2024-08-01T15:30:00Z")).toEqual(several);
    });

    it("can't tell when both buys filled at the same moment as the sale, whichever order the row names", () => {
      const sameMoment = [at("2024-07-01T14:30:00", 100, 1), ...[50, -150, 80].map((n, i) => at("2024-08-01T20:00:00", n, i + 2))];
      expect(entry(sameMoment, "2024-08-01T20:00:00Z")).toEqual({ gap: "fill_order_unknown", session: "2024-08-01" });
      expect(entry(sameMoment, "2024-08-01T20:00:00Z", [], "open_4")).toEqual({ gap: "fill_order_unknown", session: "2024-08-01" });
    });

    it("tells them apart by the order a held lot's id names, when the row's time doesn't", () => {
      expect(entry(soldAndRebought, "2024-08-01", [], "open_4")).toEqual(certain("2024-08-01"));
      expect(entry(soldAndRebought, "2024-08-01", [], "open_9")).toEqual(several);
    });

    it("still explains the days around it", () => {
      expect(entry(soldAndRebought, "2024-07-01")).toEqual(certain("2024-07-01"));
      expect(entry(soldAndRebought, "2024-08-05")).toEqual(certain("2024-08-01"));
    });

    it("needs no time when both buys are of one trade", () => {
      const added = [at("2024-08-01T14:30:00", 50, 1), at("2024-08-01T16:00:00", 80, 2)];
      expect(entry(added, "2024-08-01")).toEqual(certain("2024-08-01"));
    });
  });

  describe("a day's fills in the order they filled", () => {
    const untimed = { gap: "no_fill_times", session: "2024-08-01" };
    const unordered = { gap: "fill_order_unknown", session: "2024-08-01" };
    const heldFromJuly = at("2024-07-01T20:00:00", 100, 1);

    it("starts a new trade with a buy stored first that filled after the sale", () => {
      const orders = [at("2024-07-01T14:30:00", 100, 1), at("2024-08-01T16:00:00", 80, 2), at("2024-08-01T15:00:00", -100, 3)];
      expect(entry(orders, "2024-08-01T16:00:00Z")).toEqual(certain("2024-08-01"));
    });

    it("can't tell a buy at the open from a resting stop's sale of every share, at one moment", () => {
      const orders = [heldFromJuly, at("2024-08-01T20:00:00", -100, 5), at("2024-08-01T20:00:00", 50, 9)];
      expect(entry(orders, "2024-08-01T20:00:00Z")).toEqual(unordered);
      expect(entry(orders, "2024-08-01T20:00:00Z", [], "open_9")).toEqual(unordered);
      expect(entry(orders, "2024-07-01T20:00:00Z")).toEqual(certain("2024-07-01"));
    });

    it("can't tell a limit buy from a sale of every share at the open, at one moment", () => {
      const orders = [heldFromJuly, at("2024-08-01T20:00:00", 50, 8), at("2024-08-01T20:00:00", -100, 9)];
      expect(entry(orders, "2024-08-01T20:00:00Z")).toEqual(unordered);
    });

    it("explains a buy and a sale of one moment when either order gives the same trade", () => {
      const part = [heldFromJuly, at("2024-08-01T20:00:00", -30, 5), at("2024-08-01T20:00:00", 50, 9)];
      expect(entry(part, "2024-08-01T20:00:00Z")).toEqual(certain("2024-07-01"));
      // Every share was sold that morning, so the pair after it is a new trade's either way.
      const after = [heldFromJuly, at("2024-08-01T15:00:00", -100, 5), at("2024-08-01T20:00:00", 80, 8), at("2024-08-01T20:00:00", -20, 9)];
      expect(entry(after, "2024-08-01T20:00:00Z")).toEqual(certain("2024-08-01"));
    });

    it("can't tell without the times when the order decides the trade, until a sale leaves none", () => {
      const day = (date: string, shares: number, id: number) => ({ symbolValue: "FOXA", status: "filled", time: date, fillQuantity: shares, fillPrice: 30, orderId: id });
      const orders = [day("2024-07-01", 100, 1), day("2024-08-01", -100, 2), day("2024-08-01", 80, 3), day("2024-08-05", 20, 4), day("2024-09-03", -100, 5), day("2024-10-01", 10, 6)];
      expect(entry(orders, "2024-07-01")).toEqual(certain("2024-07-01"));
      expect(entry(orders, "2024-08-01")).toEqual(untimed);
      expect(entry(orders, "2024-08-05")).toEqual(untimed);
      expect(entry(orders, "2024-10-01")).toEqual(certain("2024-10-01"));
    });

    it("needs no times when no order of the fills could end the trade", () => {
      const day = (date: string, shares: number) => ({ symbolValue: "FOXA", status: "filled", time: date, fillQuantity: shares, fillPrice: 30 });
      expect(entry([day("2024-07-01", 100), day("2024-08-01", 80), day("2024-08-01", -50)], "2024-08-01")).toEqual(certain("2024-07-01"));
    });

    it("can't order a sale and a stored buy that was still filling around it", () => {
      const first = stored("2024-07-01T14:30:00Z", "2024-07-01T14:30:00Z", 100, 1);
      const sale = stored("2024-08-01T15:00:00Z", "2024-08-01T15:00:00Z", -100, 2);
      const around = stored("2024-08-01T14:30:00Z", "2024-08-01T16:00:00Z", 80, 3);
      const after = stored("2024-08-01T15:30:00Z", "2024-08-01T16:00:00Z", 80, 3);
      expect(entry([first, sale, around], "2024-08-01T16:00:00Z")).toEqual(unordered);
      expect(entry([first, after, sale], "2024-08-01T16:00:00Z")).toEqual(certain("2024-08-01"));
    });
  });

  describe("a split that leaves no shares", () => {
    // 1 share at a 1-for-10 leaves none; the run's record joins the buy of 3 September to that trade.
    const toNone = [split("2024-08-01", 10, 0)];
    const orders = [fill("2024-07-01", 1), fill("2024-09-03", 80), fill("2024-10-01", -80), fill("2024-11-04", 10)];
    const leftNone = { gap: "split_left_none", session: "2024-08-01" };

    it("can't tell the trade on either side of it, once the ticker is bought again", () => {
      expect(entry(orders, "2024-07-01", toNone)).toEqual(leftNone);
      expect(entry(orders, "2024-09-03", toNone)).toEqual(leftNone);
    });

    it("explains the trade after the next sale that leaves none", () => {
      expect(entry(orders, "2024-11-04", toNone)).toEqual(certain("2024-11-04"));
    });

    it("explains the trade when the ticker isn't bought again", () => {
      expect(entry([fill("2024-07-01", 1)], "2024-07-01", toNone)).toEqual(certain("2024-07-01"));
    });
  });

  it("gives one sentence for each cause", () => {
    expect(tradeEntryGapWords({ gap: "orders_cut_short" }, "FOXA")).toBe(
      "This window can't read all of this run's orders for FOXA, so it can't tell which trade this row belongs to.",
    );
    expect(tradeEntryGapWords({ gap: "no_split_record" }, "FOXA")).toBe(
      "This run has no record of splits, so this window can't tell which trade this row belongs to.",
    );
    expect(tradeEntryGapWords({ gap: "shares_not_matched" }, "FOXA")).toBe(
      "The shares in this run's orders can't be matched to the shares it recorded holding, so this window can't tell which trade this row belongs to.",
    );
    expect(tradeEntryGapWords({ gap: "no_first_buy" }, "FOXA")).toBe(
      "This run's orders hold no first buy for this row, so this window can't tell which trade it belongs to.",
    );
    expect(tradeEntryGapWords({ gap: "not_loaded" }, "FOXA")).toBe(
      "This run's orders and splits couldn't be loaded, so this window can't tell which trade this row belongs to.",
    );
    expect(tradeEntryGapWords({ gap: "fill_order_unknown", session: "2024-08-05" }, "FOXA")).toBe(
      "This run's orders don't show the full sequence of FOXA buys and sales on 5 Aug 2024, so this window can't tell which trade this row belongs to.",
    );
    expect(tradeEntryGapWords({ gap: "several_trades", session: "2024-08-05" }, "FOXA")).toBe(
      "This run bought FOXA in more than one trade on 5 Aug 2024, so this window can't tell which trade this row belongs to.",
    );
    expect(tradeEntryGapWords({ gap: "no_fill_times", session: "2024-08-05" }, "FOXA")).toBe(
      "This run's orders don't give the times of the FOXA fills on 5 Aug 2024, so this window can't tell which trade this row belongs to.",
    );
    expect(tradeEntryGapWords({ gap: "split_left_none", session: "2024-08-01" }, "FOXA")).toBe(
      "The split on 1 Aug 2024 left no shares of FOXA, and this run bought FOXA again later, so this window can't tell which trade this row belongs to.",
    );
  });
});
