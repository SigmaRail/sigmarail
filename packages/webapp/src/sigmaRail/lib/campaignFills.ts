/** Classify a symbol's filled orders into pyramid adds vs scale-out tranches. */
import type { BacktestReport, CandleBar, ClosedTradeItem } from "../types";

export type CampaignFillKind =
  | "test"
  | "add"
  | "full"
  | "time_stop"
  | "t1"
  | "t2"
  | "t3"
  | "stop"
  | "trim";

export type CampaignFill = {
  date: string;
  side: "buy" | "sell";
  /** The shares and the price as the fill traded. */
  qty: number;
  price: number;
  label: string;
  kind: CampaignFillKind;
  /** The shares open after the fill, in the shares of the fill's own day. */
  openAfter: number;
  /**
   * What the fill's shares are on the campaign's share basis (#1499): the shares of its last
   * fill when that fill left none open, the shares of the end of the run when some are open.
   */
  shares: number;
};

/**
 * A split the run recorded for the symbol. `split_factor` is LEAN's factor on the price, 0.5 for
 * a 2-for-1 and 10 for a 1-for-10 reverse split, so one old share is 1 / split_factor new ones;
 * null when the run recorded no usable one. `quantity_after` is the whole shares the run held
 * once the split was applied: LEAN rounds the holding down and pays the part share in cash, at
 * `part_share_price` a share (served: the price before the split, less a dividend of the same
 * day, in the shares after it). `reference_price` is one share's price before the split.
 */
export type RecordedSplit = {
  session: string;
  split_factor: number | null;
  quantity_after: number | null;
  reference_price?: number | null;
  part_share_price: number | null;
};

/** A split applied inside the campaign, as the fills table lists it between the fills it separates. */
export type CampaignSplit = {
  date: string;
  /** The shares the run recorded holding once the split was applied; null when it recorded none. */
  quantityAfter: number | null;
  /** The part share the split paid out in cash, if it left one. */
  partShare: PartShare | null;
};

/** The part of a share a split left, which LEAN paid in cash and the run no longer held. */
export type PartShare = {
  /** The split's session. */
  date: string;
  /** The part share, in the shares after that split, and the price of one of them if recorded. */
  qty: number;
  price: number | null;
  /** As `CampaignFill.shares`. */
  shares: number;
};

/** Why the trade a row belongs to can't be told from the run's orders (#1559). */
export type TradeEntryGap =
  | "orders_cut_short"
  | "no_split_record"
  | "shares_not_matched"
  | "no_first_buy"
  | "not_loaded"
  | "several_trades"
  | "no_fill_times"
  | "fill_order_unknown"
  | "split_left_none";

/** The trade isn't known; `session` is the day its sentence names, for the gaps that name one. */
export type TradeEntryUnknown = { gap: TradeEntryGap; session?: string };

/** The session of a trade's first buy after holding none, or why the trade can't be told. */
export type TradeEntry = { session: string; dayCertain: boolean } | TradeEntryUnknown;

/** One trade's buys share one object, so two buys are of the same trade when theirs is the same. */
type HeldTrade = {
  entry: TradeEntry;
  /** The split that left it no shares, if one did. The run's record keeps such a trade open. */
  emptiedOn: string | null;
};

/** A buy, with its order and the moment it filled when the orders give them, and the trade it belongs to. */
type TradeBuy = { date: string; at: number | null; orderId: number | null; trade: HeldTrade };

export type Campaign = {
  /** Every buy in order, each with its own trade. */
  buys: TradeBuy[];
  fills: CampaignFill[];
  partShares: PartShare[];
  /**
   * The splits applied to the campaign's share counts, oldest first: after its first fill, and on
   * or before its last fill when that fill left nothing open, or up to the end of the run when
   * shares are still open. Empty when the basis isn't known.
   */
  splits: CampaignSplit[];
  /**
   * Whether the fills are on one share basis. False when the run has no record of splits, a
   * split after the first fill has no recorded size (shares open or not: the fills on either
   * side of it can't be added up), the shares the fills make at a split are not the count the
   * run recorded holding, or a part share was paid at a price the run didn't record. The campaign's
   * share counts, average buy price and gains are then unknown, never a guess.
   */
  basisKnown: boolean;
  /** The day whose shares are the campaign's basis: its last fill's, or null for the end of the run. */
  basisDay: string | null;
  /**
   * The oldest part share the run recorded no price for, when that alone is why the basis isn't
   * known: the shares match the record, and only what the payment was is missing. Null otherwise.
   */
  unpricedPartShare: PartShare | null;
};

/** Shares closer than this are the same count: a 3-for-1 leaves 60.00000000000001, not 60. */
const SHARE_TOLERANCE = 0.0001;

function wholeIfClose(sharesCount: number): number {
  const whole = Math.round(sharesCount);
  return Math.abs(sharesCount - whole) < SHARE_TOLERANCE ? whole : sharesCount;
}

/**
 * The part of a share a split left over: the shares the fills make of the holding once restated,
 * less the whole shares the run recorded holding. Null when the two disagree: the record names
 * no count, holds more than the fills make, or holds more than one share fewer. A whole share
 * is a real part share: LEAN rounds with its own arithmetic (100 shares at a factor of
 * 0.33333333333333337 are 299, not 300; 3 shares at 38-for-1 were recorded as 113), so the
 * recorded count is the holding and nothing is rounded here. The same rule as
 * `part_share_at_split` in the backend's open lots.
 */
export function partShareAtSplit(restated: number, quantityAfter: number | null): number | null {
  if (quantityAfter == null) return null;
  const part = restated - quantityAfter;
  if (part < -SHARE_TOLERANCE || part > 1 + SHARE_TOLERANCE) return null;
  if (part <= SHARE_TOLERANCE) return 0;
  return part >= 1 - SHARE_TOLERANCE ? 1 : part;
}

/**
 * What a part share paid in cash adds to the campaign's cash out, so to its gain: its
 * shares at the price of one share after the split; null when that price wasn't recorded. The
 * one place that choice is made (#1499). The part share always counts as shares out: the run
 * no longer held it.
 */
export function partShareCash(part: PartShare): number | null {
  return part.price == null ? null : part.qty * part.price;
}

export function tickerKey(raw: string): string {
  const tok = (raw || "").trim().split(/\s+/)[0] ?? "";
  return tok.toUpperCase();
}

function isFilled(status: unknown): boolean {
  if (status === 3 || status === 2) return true;
  const s = String(status ?? "").toLowerCase();
  return s === "filled" || s === "partiallyfilled" || s === "partially_filled";
}

function orderSymbol(row: Record<string, unknown>): string {
  const sym = row.symbolValue ?? row.Symbol ?? row.symbol;
  if (typeof sym === "string") return tickerKey(sym);
  if (sym && typeof sym === "object" && "value" in (sym as object)) {
    return tickerKey(String((sym as { value: unknown }).value ?? ""));
  }
  return "";
}

/** The moment a stored time names, in milliseconds; null for a day alone or no time. */
function instantOf(t: unknown): number | null {
  const n = typeof t === "string" && /^\d+(\.\d+)?$/.test(t) ? Number(t) : t;
  if (typeof n === "number") return Number.isFinite(n) && n > 0 ? (n > 1e12 ? n : n * 1000) : null;
  if (typeof t !== "string" || !/^\d{4}-\d{2}-\d{2}[T ]\d{2}:/.test(t)) return null;
  // Stored times are UTC, whether or not they say so.
  const ms = Date.parse(/(Z|[+-]\d{2}:?\d{2})$/.test(t) ? t : `${t}Z`);
  return Number.isNaN(ms) ? null : ms;
}

/** The fill's time first, as the backend's lots read it: a resting order is placed days before. */
function orderTime(row: Record<string, unknown>): unknown {
  return row.lastFillTime ?? row.time ?? row.Time;
}

function orderDate(row: Record<string, unknown>): string | null {
  const t = orderTime(row);
  if (typeof t === "string" && t.length >= 8 && !/^\d+(\.\d+)?$/.test(t)) return t.slice(0, 10);
  const ms = instantOf(t);
  return ms == null ? null : new Date(ms).toISOString().slice(0, 10);
}

/**
 * Whether the row's date is the day of its first fill. An order event is one fill. An order kept
 * as one row has only its last fill's time, so one placed on an earlier day may have started
 * filling before it.
 */
function orderDayCertain(row: Record<string, unknown>, date: string): boolean {
  if (row.lastFillTime == null) return true;
  const placed = orderDate({ time: row.time ?? row.Time });
  return placed != null && placed >= date;
}

function orderSideQty(
  row: Record<string, unknown>,
): { side: "buy" | "sell"; qty: number } | null {
  const fillQty = Number(row.fillQuantity ?? 0);
  const qtyRaw = Number(row.quantity ?? 0);
  const dir = String(row.direction ?? "").toLowerCase();
  const qty = Math.abs(fillQty) > 0 ? Math.abs(fillQty) : Math.abs(qtyRaw);
  if (!(qty > 0)) return null;
  if (dir === "buy" || dir === "0") return { side: "buy", qty };
  if (dir === "sell" || dir === "1") return { side: "sell", qty };
  if (fillQty < 0 || qtyRaw < 0) return { side: "sell", qty };
  return { side: "buy", qty };
}

function orderPrice(row: Record<string, unknown>): number {
  const px = Number(row.fillPrice ?? row.price ?? 0);
  return Number.isFinite(px) ? px : 0;
}

function sellKindFromFrac(frac: number): CampaignFillKind {
  if (frac >= 0.9) return "stop";
  if (frac >= 0.4 && frac <= 0.62) return "time_stop";
  if (frac >= 0.15 && frac < 0.28) return "t1";
  if (frac >= 0.28 && frac < 0.38) return "t2";
  if (frac >= 0.38 && frac < 0.45) return "t3";
  return "trim";
}

function buyLabel(kind: CampaignFillKind, qty: number): string {
  const n = Number.isInteger(qty) ? String(qty) : qty.toFixed(0);
  if (kind === "test") return `TEST +${n}`;
  if (kind === "add") return `ADD +${n}`;
  if (kind === "full") return `FULL +${n}`;
  return `BUY +${n}`;
}

function sellLabel(kind: CampaignFillKind, qty: number): string {
  const n = Number.isInteger(qty) ? String(qty) : qty.toFixed(0);
  if (kind === "time_stop") return `TIME-STOP -${n}`;
  if (kind === "t1") return `T1 -${n}`;
  if (kind === "t2") return `T2 -${n}`;
  if (kind === "t3") return `T3 -${n}`;
  if (kind === "stop") return `STOP -${n}`;
  return `TRIM -${n}`;
}

/**
 * What a price of `day` is multiplied by to be a price in the shares of `through` (null: the end
 * of the run): the factors of the run's recorded splits between them. A split on `day` itself is
 * already in that day's prices and shares. A split of no recorded size counts for nothing here;
 * the caller checks for one.
 */
export function splitPriceFactor(splits: RecordedSplit[], day: string, through: string | null): number {
  return splits.reduce(
    (factor, split) =>
      split.session > day && (through == null || split.session <= through) && split.split_factor != null && split.split_factor > 0
        ? factor * split.split_factor
        : factor,
    1,
  );
}

type PriceBar = Pick<CandleBar, "date" | "open" | "high" | "low" | "close" | "volume" | "closeunadj">;

/**
 * The chart's bars in the shares the campaign is counted in (#1499). They are served adjusted for
 * every split up to today, also those after the run or the campaign ended, while fills are as
 * traded. A bar from `from` to `to` is worth its as-traded close (`closeunadj`) times the run's
 * recorded splits after it, up to `through`. The adjusted closes have no step at a split, so one
 * scale holds for the whole chart: a bar outside those days, or with no as-traded close, takes the
 * scale of the nearest such bar before it, or else of the first.
 *
 * `onBasis` is false when that can't be known: `splits` is null (the basis is unknown), a split
 * in the period has no recorded size, or no bar in it has an as-traded close. The bars are then
 * as they traded, beside the fills of their own day, and value nothing.
 */
export function barsOnBasis<T extends PriceBar>(
  bars: T[],
  { from, to, through, splits }: { from: string; to: string; through: string | null; splits: RecordedSplit[] | null },
): { bars: T[]; onBasis: boolean } {
  const asTraded = (bar: T) => (bar.closeunadj != null && bar.closeunadj > 0 && bar.close > 0 ? bar.closeunadj / bar.close : null);
  const scaled = (bar: T, scale: number): T =>
    scale === 1
      ? bar
      : { ...bar, open: bar.open * scale, high: bar.high * scale, low: bar.low * scale, close: bar.close * scale, volume: bar.volume / scale };
  const sized =
    splits != null &&
    !splits.some((split) => split.session > from && (through == null || split.session <= through) && !(split.split_factor != null && split.split_factor > 0));
  const scales = bars.map((bar) => {
    const own = asTraded(bar);
    return !sized || own == null || bar.date < from || bar.date > to ? null : own * splitPriceFactor(splits, bar.date, through);
  });
  let scale = scales.find((each) => each != null) ?? null;
  if (scale == null) return { bars: bars.map((bar) => scaled(bar, asTraded(bar) ?? 1)), onBasis: false };
  return {
    bars: bars.map((bar, i) => {
      scale = scales[i] ?? scale;
      return scaled(bar, scale!);
    }),
    onBasis: true,
  };
}

/**
 * The run's last session, as its report gives it: the last one in its session record or in the
 * index of that record. Null when it has neither: the end asked for the run can be after its last
 * session, so it doesn't stand in for one (#1593).
 */
export function runLastSession({ v3_sessions: record }: Pick<BacktestReport, "v3_sessions">): string | null {
  if (typeof record?.last_session === "string") return record.last_session;
  const sessions = Array.isArray(record?.sessions) ? (record.sessions as Array<{ session?: string } | null>) : [];
  const last = sessions.reduce((latest, each) => (each?.session && each.session > latest ? each.session : latest), "");
  return last || null;
}

/**
 * The bars a run can have a gain on: up to its last session. That session's bar takes the close
 * the run recorded, so its gain is the one the run ends with; null leaves the bar its own (#1593).
 */
export function barsInRun<T extends { date: string; close: number }>(bars: T[], lastSession: string, recordedClose: number | null): T[] {
  return bars
    .filter((bar) => bar.date <= lastSession)
    .map((bar) => (bar.date === lastSession && recordedClose != null ? { ...bar, close: recordedClose } : bar));
}

/**
 * Whether the bars as served show no adjustment between two days, so that a price in the shares
 * of one is a price in the shares of the other: known from the prices alone, without the run's
 * splits (#1499). Each day is read at its bar, or the last before it. False when either has no
 * as-traded close or is after the last bar, where a split wouldn't show. Stored prices are rounded, so a difference under 2% counts as none.
 */
export function sameSharesOnBars(bars: PriceBar[], day: string, other: string): boolean {
  const lastBarDay = bars.at(-1)?.date ?? "";
  const scaleOn = (date: string) => {
    const bar = date > lastBarDay ? null : bars.filter((each) => each.date <= date).at(-1);
    return bar?.closeunadj != null && bar.closeunadj > 0 && bar.close > 0 ? bar.closeunadj / bar.close : null;
  };
  const [a, b] = [scaleOn(day), scaleOn(other)];
  return a != null && b != null && Math.abs(a / b - 1) < 0.02;
}

type ParsedFill = {
  date: string;
  /** The moment it filled, an order kept as one row by its last fill; null when not given. */
  at: number | null;
  /** The earliest it can have started to fill: that moment, or when an order kept as one row was placed. */
  from: number | null;
  orderId: number | null;
  side: "buy" | "sell";
  qty: number;
  price: number;
  dayCertain: boolean;
};

/**
 * One day's fills in the order they filled, in groups: each group filled after the one before it,
 * and the times don't say in which order the fills inside a group did. Fills of one moment are one
 * group: the run's record dates some of them earlier than its orders do, so order numbers don't
 * settle it. Without every fill's time the day is one group, as stored.
 */
function inFillOrder(day: ParsedFill[]): ParsedFill[][] {
  if (day.some((fill) => fill.at == null)) return [day];
  const groups: Array<{ until: number; fills: ParsedFill[] }> = [];
  for (const fill of [...day].sort((a, b) => a.at! - b.at! || (a.orderId ?? 0) - (b.orderId ?? 0))) {
    let fills = [fill];
    while (groups.length > 0 && groups.at(-1)!.until >= (fill.from ?? -Infinity)) fills = [...groups.pop()!.fills, ...fills];
    groups.push({ until: fill.at!, fills });
  }
  return groups.map((group) => group.fills);
}

/**
 * Whether the order of a group's fills decides which trade its buys belong to: whether some of its
 * sales could have left no shares while a buy was still to come.
 */
function orderDecidesTrade(open: number, group: ParsedFill[]): boolean {
  const key = (shares: number) => Math.round(shares / SHARE_TOLERANCE);
  const sums = (side: ParsedFill["side"]) =>
    group
      .filter((fill) => fill.side === side)
      .reduce((all, fill) => new Set([...all, ...[...all].map((sum) => sum + key(fill.qty))]), new Set([0]));
  const bought = sums("buy");
  const everyBuy = Math.max(...bought);
  const sold = sums("sell");
  return [...bought].some((sum) => sum !== everyBuy && key(open) + sum > 0 && sold.has(key(open) + sum));
}

/**
 * The trade a row of the Trades tab belongs to (#1559): the session its shares were first bought
 * after holding none. The row's own buy must be in the orders; no earlier trade stands in for it.
 * When its day has buys of several trades, only the order a held lot's id names, or the moment
 * the row's shares were bought, tells them apart: its shares and price can be the same in both.
 */
export function tradeEntryFor({ buys }: Pick<Campaign, "buys">, row: Pick<ClosedTradeItem, "id" | "entry_time">): TradeEntry {
  const date = row.entry_time.slice(0, 10);
  const at = instantOf(row.entry_time);
  const orderId = /^open_\d+$/.test(row.id) ? Number(row.id.slice("open_".length)) : null;
  const onDay = buys.filter((buy) => buy.date === date);
  const tradesOf = (some: TradeBuy[]) => [...new Set(some.map((buy) => buy.trade))];
  const trades = tradesOf(onDay);
  if (trades.length <= 1) return trades[0]?.entry ?? { gap: "no_first_buy" };
  // Two records of one moment can differ in their last millisecond.
  const sameTime = tradesOf(onDay.filter((buy) => at != null && buy.at != null && Math.abs(buy.at - at) <= 1));
  const sameOrder = tradesOf(onDay.filter((buy) => orderId != null && buy.orderId === orderId));
  const settled = [sameOrder, sameTime].find((some) => some.length === 1);
  if (settled) return settled[0]!.entry;
  return trades.map((trade) => trade.entry).find((entry) => "gap" in entry) ?? { gap: "several_trades", session: date };
}

/**
 * The symbol's fills, oldest first, with the part shares its splits left. A split takes effect
 * before the open of its session, so the shares open are restated at each of the run's recorded
 * `splits` before a fill on or after it, and become the whole shares the run recorded holding.
 *
 * The campaign's share basis is the shares of its last fill when that fill left none open: a
 * split after it didn't touch the campaign. With shares still open it is the end of the run.
 */
export function campaignForSymbol(orders: unknown[], symbol: string, splits: RecordedSplit[] | null): Campaign {
  const want = tickerKey(symbol);
  const read: ParsedFill[] = [];
  for (const raw of orders) {
    if (!raw || typeof raw !== "object") continue;
    const row = raw as Record<string, unknown>;
    if (!isFilled(row.status ?? row.Status)) continue;
    if (orderSymbol(row) !== want) continue;
    const date = orderDate(row);
    const sideQty = orderSideQty(row);
    const price = orderPrice(row);
    if (!date || !sideQty || !(price > 0)) continue;
    const id = Number(row.orderId ?? row.id ?? NaN);
    read.push({
      date,
      at: instantOf(orderTime(row)),
      from: instantOf(row.time ?? row.Time),
      orderId: Number.isFinite(id) ? id : null,
      side: sideQty.side,
      qty: sideQty.qty,
      price,
      dayCertain: orderDayCertain(row, date),
    });
  }
  const byDay = new Map<string, ParsedFill[]>();
  for (const fill of read) byDay.set(fill.date, [...(byDay.get(fill.date) ?? []), fill]);
  const groups = [...byDay]
    .sort(([a], [b]) => a.localeCompare(b))
    .flatMap(([date, day]) => inFillOrder(day).map((group) => ({ date, group })));

  const recorded = [...(splits ?? [])].sort((a, b) => a.session.localeCompare(b.session));
  const fills: Array<Omit<CampaignFill, "shares">> = [];
  const parts: Array<Pick<PartShare, "date" | "qty" | "price">> = [];
  let basisKnown = splits != null;
  let openQty = 0;
  let buyIndex = 0;
  let nextSplit = 0;
  // The trade the shares held belong to, from its first buy to the sale that leaves none; and why
  // it can't be told, once a count is in doubt: no later sale is then known to leave none.
  // A split that leaves none doesn't end it: the run's record joins the next buy to it.
  const buys: TradeBuy[] = [];
  let held: HeldTrade | null = null;
  let heldGap: TradeEntryGap | null = null;
  const applySplit = (split: RecordedSplit) => {
    if (held && split.quantity_after === 0) held.emptiedOn ??= split.session;
    const factor = split.split_factor != null && split.split_factor > 0 ? split.split_factor : null;
    if (factor == null) {
      // Fills before and after it are in shares of two kinds, whether or not any were open.
      if (fills.length > 0) basisKnown = false;
      if (openQty > 0) heldGap ??= "shares_not_matched";
      return;
    }
    // Nothing held and no count recorded: nothing to compare.
    if (openQty === 0 && split.quantity_after == null) return;
    const restated = openQty / factor;
    const part = partShareAtSplit(restated, split.quantity_after);
    if (part == null) {
      basisKnown = false;
      heldGap ??= "shares_not_matched";
      openQty = wholeIfClose(restated);
      return;
    }
    if (part > 0) {
      parts.push({ date: split.session, qty: part, price: split.part_share_price ?? null });
    }
    openQty = split.quantity_after!;
    if (openQty === 0) buyIndex = 0;
  };
  const applySplitsTo = (date: string) => {
    while (nextSplit < recorded.length && recorded[nextSplit]!.session <= date) {
      applySplit(recorded[nextSplit]!);
      nextSplit += 1;
    }
  };
  /** The trade a buy belongs to. `unordered` is its group's, when the order inside it decides it. */
  const tradeOfBuy = (session: string, dayCertain: boolean, unordered: HeldTrade | null): HeldTrade => {
    if (held?.emptiedOn != null) held.entry = { gap: "split_left_none", session: held.emptiedOn };
    held = unordered ?? held ?? { entry: { session, dayCertain }, emptiedOn: null };
    return heldGap ? { entry: { gap: heldGap }, emptiedOn: null } : held;
  };
  for (const { date, group } of groups) {
    if (splits == null && date > groups[0]!.date) heldGap ??= "no_split_record";
    applySplitsTo(date);
    const unorderedGap = group.some((fill) => fill.at == null) ? "no_fill_times" : "fill_order_unknown";
    const unordered: HeldTrade | null = orderDecidesTrade(openQty, group) ? { entry: { gap: unorderedGap, session: date }, emptiedOn: null } : null;
    for (const { side, qty, price, at, orderId, dayCertain } of group) {
      const fill = { date, side, qty, price };
      if (fill.side === "buy") {
        const kind: CampaignFillKind =
          buyIndex === 0 ? "test" : buyIndex === 1 ? "add" : "full";
        buyIndex += 1;
        openQty += fill.qty;
        buys.push({ date, at, orderId, trade: tradeOfBuy(date, dayCertain, unordered) });
        fills.push({
          ...fill,
          kind,
          label: buyLabel(kind, fill.qty),
          openAfter: openQty,
        });
        continue;
      }
      const frac = openQty > 0 ? fill.qty / openQty : 1;
      const kind = sellKindFromFrac(frac);
      if (fill.qty > openQty + SHARE_TOLERANCE) heldGap ??= "shares_not_matched";
      openQty = wholeIfClose(Math.max(0, openQty - fill.qty));
      if (openQty === 0) {
        buyIndex = 0;
        held = null;
      }
      fills.push({
        ...fill,
        kind,
        label: sellLabel(kind, fill.qty),
        openAfter: openQty,
      });
    }
  }
  // Shares still open are carried through the splits after the last fill; a campaign that fill
  // closed is not.
  const lastFill = fills[fills.length - 1]?.date ?? "";
  const basisDay = openQty > 0 ? null : lastFill;
  while (basisDay == null && nextSplit < recorded.length) {
    applySplit(recorded[nextSplit]!);
    nextSplit += 1;
  }

  const firstFill = fills[0]?.date ?? "";
  const onBasis = <T extends { date: string; qty: number }>(row: T) => ({
    ...row,
    shares: wholeIfClose(row.qty / splitPriceFactor(recorded, row.date, basisDay)),
  });
  const partShares = parts.map(onBasis);
  const unpriced = partShares.find((part) => partShareCash(part) == null) ?? null;
  const unpricedPartShare = fills.length > 0 && basisKnown ? unpriced : null;
  if (unpriced) basisKnown = false;
  const applied = recorded.filter(
    (split) =>
      fills.length > 0 &&
      split.session > firstFill &&
      (basisDay == null || split.session <= basisDay) &&
      split.split_factor != null &&
      split.split_factor > 0,
  );
  return {
    buys,
    fills: fills.map(onBasis),
    partShares,
    splits: basisKnown
      ? applied.map((split) => ({
          date: split.session,
          quantityAfter: split.quantity_after,
          partShare: partShares.find((part) => part.date === split.session) ?? null,
        }))
      : [],
    basisKnown: fills.length === 0 || basisKnown,
    basisDay,
    unpricedPartShare,
  };
}

/** The symbol's fills alone: see `campaignForSymbol`. */
export function campaignFillsForSymbol(
  orders: unknown[],
  symbol: string,
  splits: RecordedSplit[] | null = [],
): CampaignFill[] {
  return campaignForSymbol(orders, symbol, splits).fills;
}

/**
 * Shares bought, sold and left, on the campaign's share basis (#1499). A part share a split left
 * is out with the shares sold: the run no longer held it.
 */
export function campaignShareTotals(fills: CampaignFill[], partShares: PartShare[] = []): {
  bought: number;
  sold: number;
  remaining: number;
} {
  let bought = 0;
  let sold = 0;
  for (const f of fills) {
    if (f.side === "buy") bought += f.shares;
    else sold += f.shares;
  }
  for (const part of partShares) sold += part.shares;
  bought = wholeIfClose(bought);
  sold = wholeIfClose(sold);
  return { bought, sold, remaining: wholeIfClose(Math.max(0, bought - sold)) };
}

export type CampaignPerformance = {
  bought: number;
  sold: number;
  remaining: number;
  cashIn: number;
  cashOut: number;
  /** Cash paid for every buy over every share bought, sold shares included: not the cost of those held. */
  avgEntry: number;
  /** What the shares left are worth at the mark: 0 when none are left, null when some are and there is no mark. */
  held: number | null;
  /** cashOut + held - cashIn; null, with the return, when `held` is. */
  totalPnl: number | null;
  returnPct: number | null;
  firstDate: string | null;
  lastFillDate: string | null;
  /** The price of the campaign's last sell fill, or null if it has sold nothing. */
  lastSellPrice: number | null;
  markPrice: number | null;
};

export function campaignPerformance(
  fills: CampaignFill[],
  markPrice: number | null,
  partShares: PartShare[] = [],
): CampaignPerformance | null {
  if (fills.length === 0) return null;
  const { bought, sold, remaining } = campaignShareTotals(fills, partShares);
  let cashIn = 0;
  let cashOut = 0;
  for (const f of fills) {
    const notional = f.qty * f.price;
    if (f.side === "buy") cashIn += notional;
    else cashOut += notional;
  }
  for (const part of partShares) cashOut += partShareCash(part) ?? 0;
  const avgEntry = bought > 0 ? cashIn / bought : 0;
  const mark = markPrice != null && markPrice > 0 ? markPrice : null;
  const held = remaining === 0 ? 0 : mark != null ? remaining * mark : null;
  const totalPnl = held == null ? null : cashOut + held - cashIn;
  const returnPct = totalPnl == null ? null : cashIn > 0 ? totalPnl / cashIn : 0;
  return {
    bought,
    sold,
    remaining,
    cashIn,
    cashOut,
    avgEntry,
    held,
    totalPnl,
    returnPct,
    firstDate: fills[0]?.date ?? null,
    lastFillDate: fills[fills.length - 1]?.date ?? null,
    lastSellPrice: [...fills].reverse().find((f) => f.side === "sell")?.price ?? null,
    markPrice: mark,
  };
}

export type CampaignMarkPoint = {
  date: string;
  remaining: number;
  avgEntry: number;
  cashIn: number;
  totalPnl: number;
  returnPct: number;
  /** No shares are held, and the last of them left before this bar's day. */
  flatSinceEarlierDay: boolean;
};

/** The campaign's marks while it holds shares, and on the bar it sells the last: the chart's shading. */
export function campaignMarkSeries(
  fills: CampaignFill[],
  bars: Array<{ date: string; close: number }>,
  partShares: PartShare[] = [],
): CampaignMarkPoint[] {
  return campaignGainByBar(fills, bars, partShares).filter((point) => !point.flatSinceEarlierDay);
}

/**
 * Mark-to-market of the whole campaign at each bar close from its first buy (fills dated that day
 * or earlier). A bar with no shares held keeps the gain of the last sale (#1547). The bars are on
 * the campaign's share basis, as its fills' `shares` are: see `barsOnBasis` (#1499).
 */
export function campaignGainByBar(
  fills: CampaignFill[],
  bars: Array<{ date: string; close: number }>,
  partShares: PartShare[] = [],
): CampaignMarkPoint[] {
  if (fills.length === 0 || bars.length === 0) return [];
  // A part share leaves at its split, before that session's fills.
  const events = [
    ...partShares.map((part) => ({ date: part.date, side: "sell" as const, cash: partShareCash(part) ?? 0, shares: part.shares })),
    ...fills.map((f) => ({ date: f.date, side: f.side, cash: f.qty * f.price, shares: f.shares })),
  ].sort((a, b) => a.date.localeCompare(b.date));
  let ei = 0;
  let cashIn = 0;
  let cashOut = 0;
  let remaining = 0;
  let bought = 0;
  let lastFillDate: string | null = null;
  const out: CampaignMarkPoint[] = [];
  for (const bar of bars) {
    while (ei < events.length && events[ei]!.date <= bar.date) {
      const event = events[ei]!;
      if (event.side === "buy") {
        cashIn += event.cash;
        remaining += event.shares;
        bought += event.shares;
      } else {
        cashOut += event.cash;
        remaining = wholeIfClose(Math.max(0, remaining - event.shares));
      }
      lastFillDate = event.date;
      ei += 1;
    }
    if (bought === 0) continue;
    const totalPnl = cashOut + remaining * bar.close - cashIn;
    const returnPct = cashIn > 0 ? (totalPnl / cashIn) * 100 : 0;
    out.push({
      date: bar.date,
      remaining,
      avgEntry: cashIn / bought,
      cashIn,
      totalPnl,
      returnPct,
      flatSinceEarlierDay: remaining === 0 && lastFillDate != null && lastFillDate < bar.date,
    });
  }
  return out;
}

export type HoldingSignRun = {
  startDate: string;
  endDate: string;
  positive: boolean;
};

export function campaignHoldingSignRuns(
  marks: CampaignMarkPoint[],
): HoldingSignRun[] {
  const runs: HoldingSignRun[] = [];
  for (const m of marks) {
    const positive = m.totalPnl >= 0;
    const last = runs[runs.length - 1];
    if (last && last.positive === positive) {
      last.endDate = m.date;
    } else {
      runs.push({ startDate: m.date, endDate: m.date, positive });
    }
  }
  return runs;
}

export const CAMPAIGN_FILL_COLORS: Record<CampaignFillKind, string> = {
  test: "#10b981",
  add: "#34d399",
  full: "#6ee7b7",
  time_stop: "#f59e0b",
  t1: "#f43f5e",
  t2: "#e11d48",
  t3: "#be123c",
  stop: "#881337",
  trim: "#fb7185",
};
