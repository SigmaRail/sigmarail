import type { BacktestReport } from "../types";

/**
 * Trading-cost words (#865, the Architect's verdict). Trading cost = fees (commission + fees) +
 * slippage, in dollars. Slippage is always applied when stated; it is in the fill price and so in
 * the returns. A run from before fills recorded it says its dollars weren't recorded, never that
 * slippage wasn't applied.
 */

const dollars = (v: number) => `$${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const finite = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

export const SLIPPAGE_EXPLANATION =
  "Slippage is the price given up on each fill: buys filled higher and sells lower than the price before costs. It is already in the returns.";

export const SLIPPAGE_NOT_RECORDED =
  "Slippage was applied to the fill prices, but its dollars weren't recorded for this run.";

/** A cost in dollars; "not recorded" when a fill left the term out, never $0.00 (#1486). */
const dollarsOrNotRecorded = (v: number | null) => (v == null ? "not recorded" : dollars(v));

/**
 * "Trading costs $X: fees $Y, slippage $Z (5 bps)", or the not-recorded sentence, or null.
 * A term the totals don't hold is not recorded, and so is any sum it is part of; a recorded 0 is $0.00.
 */
export function tradingCostsLine(report: BacktestReport): { line: string; explanation?: string } | null {
  const costs = report.costs;
  if (!costs || costs.stated !== true) return null;
  const bps = finite(costs.slippage_bps);
  const totals = costs.totals;
  if (totals) {
    const commission = finite(totals.commission);
    const otherFees = finite(totals.fees);
    const fees = commission == null || otherFees == null ? null : commission + otherFees;
    const slippage = finite(totals.slippage);
    const total = fees == null || slippage == null ? null : fees + slippage;
    const rate = bps != null ? ` (${bps} bps)` : "";
    return {
      line: `Trading costs ${dollarsOrNotRecorded(total)}: fees ${dollarsOrNotRecorded(fees)}, slippage ${dollarsOrNotRecorded(slippage)}${rate}`,
      explanation: SLIPPAGE_EXPLANATION,
    };
  }
  if (bps != null && bps > 0) return { line: SLIPPAGE_NOT_RECORDED };
  return null;
}

/** A fill's costs block as the runtime records it (ADR 0046). */
export type FillCosts = { slippage_bps?: number; slippage?: number; commission?: number; fees?: number };
export type OrderEventWithCosts = { costs?: FillCosts | null; fill_quantity?: number | null };

/**
 * "Slippage $Z (5.0 bps): filled at $P, $Q before slippage" for one order, from its fills' costs
 * blocks; null when no fill recorded one.
 */
export function orderSlippageWords(order: {
  quantity: number;
  fill_price?: number | null;
  fill_quantity?: number | null;
  events?: OrderEventWithCosts[] | null;
}): string | null {
  const blocks = (order.events ?? [])
    .map((e) => e?.costs)
    .filter((c): c is FillCosts => Boolean(c && typeof c === "object"));
  if (!blocks.length) return null;
  const slippage = blocks.reduce((sum, c) => sum + (finite(c.slippage) ?? 0), 0);
  const bps = finite(blocks[0]!.slippage_bps);
  const rate = bps != null ? ` (${bps.toFixed(1)} bps)` : "";
  const price = finite(order.fill_price);
  const shares = Math.abs(finite(order.fill_quantity) ?? 0);
  if (price == null || shares === 0) return `Slippage ${dollars(slippage)}${rate}`;
  // A buy filled higher than the price before slippage, a sell lower.
  const perShare = slippage / shares;
  const before = order.quantity >= 0 ? price - perShare : price + perShare;
  return `Slippage ${dollars(slippage)}${rate}: filled at ${dollars(price)}, ${dollars(before)} before slippage`;
}
