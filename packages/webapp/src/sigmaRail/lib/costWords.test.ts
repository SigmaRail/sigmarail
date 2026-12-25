import type { BacktestReport } from "../types";
import { orderSlippageWords, SLIPPAGE_NOT_RECORDED, tradingCostsLine } from "./costWords";

describe("trading costs (#865)", () => {
  it("splits trading costs into fees and slippage, in dollars", () => {
    const report = { costs: { stated: true, slippage_bps: 5, totals: { commission: 120, fees: 20.95, slippage: 61.5 } } } as BacktestReport;
    expect(tradingCostsLine(report)?.line).toBe("Trading costs $202.45: fees $140.95, slippage $61.50 (5 bps)");
    expect(tradingCostsLine(report)?.explanation).toMatch(/already in the returns/);
  });

  it("shows a recorded zero as $0.00 and a term no fill recorded as not recorded (#1486)", () => {
    const recordedZero = { costs: { stated: true, slippage_bps: 25, totals: { commission: 0, fees: 0, slippage: 61.5 } } } as BacktestReport;
    expect(tradingCostsLine(recordedZero)?.line).toBe("Trading costs $61.50: fees $0.00, slippage $61.50 (25 bps)");
    const feesMissing = { costs: { stated: true, slippage_bps: 25, totals: { commission: 120, fees: null, slippage: 61.5 } } } as BacktestReport;
    expect(tradingCostsLine(feesMissing)?.line).toBe(
      "Trading costs: fees not recorded, slippage $61.50 (25 bps). No total, because fees weren't recorded.",
    );
    // Fees are commission and other fees together: without the commission they aren't known either.
    const commissionMissing = { costs: { stated: true, slippage_bps: 25, totals: { commission: null, fees: 20.95, slippage: 61.5 } } } as BacktestReport;
    expect(tradingCostsLine(commissionMissing)?.line).toBe(
      "Trading costs: fees not recorded, slippage $61.50 (25 bps). No total, because fees weren't recorded.",
    );
    const slippageMissing = { costs: { stated: true, slippage_bps: 25, totals: { commission: 10, fees: 2.4 } } } as BacktestReport;
    expect(tradingCostsLine(slippageMissing)?.line).toBe(
      "Trading costs: fees $12.40, slippage not recorded (25 bps). No total, because slippage wasn't recorded.",
    );
    expect(tradingCostsLine(slippageMissing)?.explanation).toMatch(/already in the returns/);
  });

  it("says in one sentence that neither fees nor slippage was recorded, with the rate the run states (#1486)", () => {
    const totals = { commission: null, fees: null, slippage: null };
    const neither = { costs: { stated: true, slippage_bps: 25, totals } } as BacktestReport;
    expect(tradingCostsLine(neither)).toEqual({
      line: "Trading costs weren't recorded for this run (slippage of 25 bps was applied).",
      explanation: "Slippage is the price given up on each fill: buys filled higher and sells lower than the price before costs. It is already in the returns.",
    });
    // Commission alone doesn't make the fees known.
    const commissionOnly = { costs: { stated: true, slippage_bps: 25, totals: { commission: 120 } } } as BacktestReport;
    expect(tradingCostsLine(commissionOnly)?.line).toBe("Trading costs weren't recorded for this run (slippage of 25 bps was applied).");
    const noRate = { costs: { stated: true, totals } } as BacktestReport;
    expect(tradingCostsLine(noRate)).toEqual({ line: "Trading costs weren't recorded for this run." });
    expect(tradingCostsLine({ costs: { stated: true, slippage_bps: 0, totals } } as BacktestReport)?.line).toBe("Trading costs weren't recorded for this run.");
  });

  it("says an older run's slippage was applied but its dollars weren't recorded", () => {
    const report = { costs: { stated: true, slippage_bps: 5 } } as BacktestReport;
    expect(tradingCostsLine(report)?.line).toBe(SLIPPAGE_NOT_RECORDED);
    expect(tradingCostsLine({ costs: { stated: true, slippage_bps: 0 } } as BacktestReport)).toBeNull();
  });

  it("gives an order's slippage with the price before it", () => {
    const buy = { quantity: 100, fill_price: 41.25, fill_quantity: 100, events: [{ costs: { slippage_bps: 5, slippage: 2.06 } }] };
    expect(orderSlippageWords(buy)).toBe("Slippage $2.06 (5.0 bps): filled at $41.25, $41.23 before slippage");
    const sell = { quantity: -100, fill_price: 41.25, fill_quantity: -100, events: [{ costs: { slippage_bps: 5, slippage: 2.06 } }] };
    expect(orderSlippageWords(sell)).toBe("Slippage $2.06 (5.0 bps): filled at $41.25, $41.27 before slippage");
    expect(orderSlippageWords({ quantity: 1, events: [{}] })).toBeNull();
  });
});
