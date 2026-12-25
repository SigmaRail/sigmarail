/** The sentences about splits on the Trades tab and the trade chart. The words are agreed in #1499. */

import type { ClosedTradeItem } from "../types";
import type { PartShare } from "./campaignFills";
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
  "This run has no record of splits, so this box doesn't show the campaign's shares left, average cost, gains or total.";

/** Beneath the campaign box when the symbol's shares can't be matched to the run's record. */
export const SHARES_NOT_MATCHED_BOX =
  "The shares in this run's orders can't be matched to the shares it recorded holding, so this box doesn't show the campaign's shares left, average cost, gains or total.";

/** A part share a split paid out in cash: beneath the priced campaign box, and the hover on the split's row. */
export function partSharePaidWords(part: Pick<PartShare, "date" | "qty" | "price">): string {
  return `The split on ${formatDate(part.date)} left ${partShareWords(part.qty)}, which the run paid out in cash at ${price(part.price)} a share. That payment is not a fill, and it is counted in the gains here.`;
}

function splitDates(sessions: string[]): string {
  const dates = sessions.map((session) => formatDate(session));
  if (dates.length <= 1) return `split on ${dates[0] ?? formatDate(null)}`;
  return `splits on ${dates.slice(0, -1).join(", ")} and ${dates[dates.length - 1]}`;
}

/** An open lot held through a split: what it was bought as and what it is now. Null for any other lot. */
export function restatedLotWords(lot: Pick<ClosedTradeItem, "quantity" | "entry_price" | "restated_from">): string | null {
  const from = lot.restated_from;
  if (!from) return null;
  const words = `Bought as ${sharesWords(from.quantity)} at ${price(from.entry_price)}. After the ${splitDates(from.splits)} they are ${sharesWords(lot.quantity)} at ${price(lot.entry_price)} each.`;
  return from.paid_out != null && from.paid_out > 0 ? `${words} The other ${partShareWords(from.paid_out)} was paid out in cash.` : words;
}

/** Beneath the fills table when it lists a split; `paidOut` is the part shares counted as sold. */
export function fillsSplitNote(paidOut: number): string {
  const words =
    "Each row shows shares and price as traded. Bought, sold and Net are counted in the shares as they were after the last split in this table.";
  return paidOut > 0 ? `${words} Sold includes the ${partShareWords(paidOut)} paid out in cash.` : words;
}
