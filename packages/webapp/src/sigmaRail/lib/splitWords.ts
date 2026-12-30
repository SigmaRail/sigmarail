/** The sentences about splits on the Trades tab and the trade chart. The words are agreed in #1499. */

import type { ClosedTradeItem } from "../types";
import type { PartShare, TradeEntryUnknown } from "./campaignFills";
import { formatDate, formatMoney, formatNumber } from "./format";

const price = (v: number | null | undefined) => formatMoney(v, { digits: 2 });

/** A share count as it is, fractions included: "200", "4.5", "0.3". */
export function shareCount(n: number): string {
  const whole = Math.round(n);
  if (Math.abs(n - whole) < 0.0001) return formatNumber(whole);
  return formatNumber(n, { digits: 4 }).replace(/0+$/, "");
}

/** "200 shares", "1 share", "4.5 shares". */
export function sharesWords(n: number): string {
  const count = shareCount(n);
  return `${count} ${count === "1" ? "share" : "shares"}`;
}

/** A part share paid out in cash: "0.5 of a share", or "1 share" when it is a whole one. */
export function partShareWords(n: number): string {
  return n < 1 - 0.0001 ? `${shareCount(n)} of a share` : sharesWords(n);
}

/** Beneath the campaign box when the run has no record of splits. */
export const NO_SPLIT_RECORD_BOX =
  "This run has no record of splits, so this box doesn't show the campaign's shares left, average buy price, sales, gains or total.";

/** Beneath the campaign box when the symbol's shares can't be matched to the run's record. */
export const SHARES_NOT_MATCHED_BOX =
  "The shares in this run's orders can't be matched to the shares it recorded holding, so this box doesn't show the campaign's shares left, average buy price, sales, gains or total.";

/** Shares of a lot still held, with the verb for the count: "1 share of this lot is", "0.5 of a share of this lot is", "4.5 shares of this lot are". */
function stillHeldWords(n: number): string {
  return `${partShareWords(n)} of this lot ${n > 1 + 0.0001 ? "are" : "is"} still held`;
}

/** Beneath the campaign box, beside the button that asks again, when the run's open lots and splits failed to load. */
export const LOTS_NOT_LOADED_BOX =
  "This run's open lots and splits couldn't be loaded, so this box doesn't show the campaign's shares left, average buy price, sales, gains or total.";

/** Beneath the campaign box when a split's shares match but its part share has no recorded price. */
export function partShareNoPriceBox(part: Pick<PartShare, "date" | "qty">): string {
  return `The split on ${formatDate(part.date)} paid out ${partShareWords(part.qty)} in cash and this run has no record of its price, so this box doesn't show the campaign's shares left, average buy price, sales, gains or total.`;
}

/** A part share a split paid out in cash: beneath the priced campaign box, and the hover on the split's row. */
export function partSharePaidWords(part: Pick<PartShare, "date" | "qty" | "price">): string {
  return `The split on ${formatDate(part.date)} left ${partShareWords(part.qty)}, which the run paid out in cash at ${price(part.price)} a share. That payment is not a fill, and it is counted in the gains here.`;
}

function splitDates(sessions: string[]): string {
  const dates = sessions.map((session) => formatDate(session));
  if (dates.length <= 1) return `The split on ${dates[0] ?? formatDate(null)}`;
  return `The splits on ${dates.slice(0, -1).join(", ")} and ${dates[dates.length - 1]}`;
}

/**
 * An open lot held through a split: the whole purchase as it was made, its price per share now and
 * the shares still held, then one sentence for each split that paid a part share out of it, in
 * that split's own shares. Null for any other lot.
 */
export function restatedLotWords(lot: Pick<ClosedTradeItem, "quantity" | "entry_price" | "restated_from">): string | null {
  const from = lot.restated_from;
  if (!from) return null;
  return [
    `Bought as ${sharesWords(from.quantity)} at ${price(from.entry_price)}. ${splitDates(from.splits)} made that ${price(lot.entry_price)} a share, and ${stillHeldWords(lot.quantity)}.`,
    ...(from.paid_out ?? []).map((paid) => `The split on ${formatDate(paid.session)} paid out ${partShareWords(paid.shares)} of this lot in cash.`),
  ].join(" ");
}

/** Beneath the fills table when it lists a split; `paidOut` is the part shares counted as sold. */
export function fillsSplitNote(paidOut: number): string {
  const words =
    "Each row shows shares and price as traded. Bought, sold and Net are counted in the shares as they were after the last split in this table.";
  return paidOut > 0 ? `${words} Sold includes the ${partShareWords(paidOut)} paid out in cash.` : words;
}

/** Why the trade window can't tell which trade its row belongs to. The words are agreed in #1559. */
export function tradeEntryGapWords({ gap, session }: TradeEntryUnknown, symbol: string): string {
  switch (gap) {
    case "orders_cut_short":
      return `This window can't read all of this run's orders for ${symbol}, so it can't tell which trade this row belongs to.`;
    case "no_split_record":
      return "This run has no record of splits, so this window can't tell which trade this row belongs to.";
    case "shares_not_matched":
      return "The shares in this run's orders can't be matched to the shares it recorded holding, so this window can't tell which trade this row belongs to.";
    case "no_first_buy":
      return "This run's orders hold no first buy for this row, so this window can't tell which trade it belongs to.";
    case "not_loaded":
      return "This run's orders and splits couldn't be loaded, so this window can't tell which trade this row belongs to.";
    case "several_trades":
      return `This run bought ${symbol} in more than one trade on ${formatDate(session)}, so this window can't tell which trade this row belongs to.`;
    case "no_fill_times":
      return `This run's orders don't give the times of the ${symbol} fills on ${formatDate(session)}, so this window can't tell which trade this row belongs to.`;
    case "fill_order_unknown":
      return `This run's orders don't show the full sequence of ${symbol} buys and sales on ${formatDate(session)}, so this window can't tell which trade this row belongs to.`;
    case "split_left_none":
      return `The split on ${formatDate(session)} left no shares of ${symbol}, and this run bought ${symbol} again later, so this window can't tell which trade this row belongs to.`;
  }
}
