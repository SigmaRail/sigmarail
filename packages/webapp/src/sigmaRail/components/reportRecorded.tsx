import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@sb/webapp-core/components/ui/dialog";

import { formatDate, formatMoney, formatNumber, MISSING } from "../lib/format";
import type { ClosedTradeItem } from "../types";
import type { CandidateItem } from "./workbench/UniversalCandidateExplorer";

const DECISIONS = new Set<NonNullable<CandidateItem["decision"]>>(["bought", "rejected_risk", "passed_rank", "holding", "none"]);

const finite = (v: unknown): number | undefined => {
  if (v == null || v === "") return undefined;
  const n = Number(v);
  return Number.isFinite(n) ? n : undefined;
};

const tickerOf = (x: unknown): string | undefined => {
  if (typeof x === "string") return x;
  if (x && typeof x === "object") {
    const o = x as Record<string, unknown>;
    const t = o.ticker ?? o.symbol;
    return typeof t === "string" ? t : undefined;
  }
  return undefined;
};

/**
 * The day scrubber's candidates for one recorded day snapshot (#551). A decision or target
 * weight is shown only when the snapshot recorded it for that candidate. A candidate in the
 * day's recorded holdings reads as held; anything else has no decision, never a made-up one.
 */
export function scrubberCandidates(snapshot: { candidates?: unknown; holdings?: unknown } | null | undefined): CandidateItem[] {
  if (!snapshot || !Array.isArray(snapshot.candidates)) return [];
  const held = new Set(
    (Array.isArray(snapshot.holdings) ? snapshot.holdings : []).map(tickerOf).filter((t): t is string => Boolean(t)),
  );
  return snapshot.candidates.flatMap((raw): CandidateItem[] => {
    const ticker = tickerOf(raw);
    if (!ticker) return [];
    const c = (typeof raw === "object" && raw ? raw : {}) as Record<string, unknown>;
    const recorded = typeof c.decision === "string" && DECISIONS.has(c.decision as never) ? (c.decision as CandidateItem["decision"]) : undefined;
    return [
      {
        ticker,
        price: finite(c.price ?? c.close),
        rs_rating: finite(c.rs_rating),
        technical_rating: finite(c.technical_rating),
        setup_quality_rating: finite(c.setup_quality_rating),
        atr_pct: finite(c.atr_pct),
        sector: typeof c.sector === "string" ? c.sector : undefined,
        decision: recorded ?? (held.has(ticker) ? "holding" : "none"),
        target_weight: finite(c.target_weight),
      },
    ];
  });
}

/** One order as recorded, with only the fields it has (#551). */
export type OrderFact = { label: string; value: string };

/** `orderFeeAmount` is the order-events artifact's field; `orderFee` is LEAN's nested order fee. */
const ORDER_FEE_KEYS = ["orderFeeAmount", "orderFee", "fee", "fees", "fee_amount"] as const;

function feeOf(row: Record<string, unknown>): number | undefined {
  for (const key of ORDER_FEE_KEYS) {
    const v = row[key];
    if (v && typeof v === "object") {
      const o = v as Record<string, unknown>;
      const inner = o.value && typeof o.value === "object" ? (o.value as Record<string, unknown>).amount : o.amount ?? o.Amount;
      const n = finite(inner);
      if (n != null) return n;
    } else {
      const n = finite(v);
      if (n != null) return n;
    }
  }
  return undefined;
}

/**
 * A status or side in sentence case: "filled" → "Filled", "sell" → "Sell", and the engine's
 * PascalCase split into words: "PartiallyFilled" → "Partially filled".
 */
const capital = (word: string) => {
  const words = word.replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase();
  return words ? words[0]!.toUpperCase() + words.slice(1) : words;
};

/** An order event's fields in the page's words (#1003): what the Orders table and its cards show. */
export type OrderWords = {
  /** The UTC day of the order, for matching it to a trade; the missing mark when unknown. */
  isoDay: string;
  day: string;
  dir: string;
  side: string;
  shares: string;
  fillPrice: string;
  status: string;
  sym: string;
};

export function orderWords(row: Record<string, unknown>): OrderWords {
  const timeNum = typeof row.time === "number" ? row.time : Number(row.time);
  const isoDay = !Number.isNaN(timeNum) && timeNum > 0 ? new Date(timeNum > 1e12 ? timeNum : timeNum * 1000).toISOString().slice(0, 10) : MISSING;
  const dir = String(row.direction ?? row.Direction ?? MISSING).toLowerCase();
  const qty = finite(row.quantity);
  const fill = finite(row.fillPrice);
  const status = row.status ?? row.Status;
  return {
    isoDay,
    day: isoDay === MISSING ? MISSING : formatDate(isoDay),
    dir,
    side: dir === MISSING ? MISSING : capital(dir),
    // The side says which way: a sell's shares are a count, never "-16".
    shares: qty == null ? MISSING : formatNumber(Math.abs(qty)),
    fillPrice: fill != null && fill > 0 ? formatMoney(fill, { digits: 2 }) : MISSING,
    status: status == null || status === "" ? MISSING : capital(String(status)),
    sym: String(row.symbolValue ?? row.Symbol ?? row.symbol ?? MISSING),
  };
}

export function orderFacts(row: Record<string, unknown>, timeStr: string, dir: string): OrderFact[] {
  const facts: OrderFact[] = [];
  const add = (label: string, value: string | undefined) => {
    if (value != null && value !== "" && value !== "—") facts.push({ label, value });
  };
  add("Date", /^\d{4}-\d{2}-\d{2}/.test(timeStr) ? formatDate(timeStr.slice(0, 10)) : timeStr);
  add("Side", dir === "—" ? undefined : capital(dir));
  const status = row.status ?? row.Status;
  add("Status", status == null ? undefined : capital(String(status)));
  const type = row.type ?? row.Type;
  add("Order type", type == null ? undefined : String(type));
  const qty = finite(row.quantity);
  add("Shares", qty == null ? undefined : formatNumber(Math.abs(qty)));
  const filled = finite(row.fillQuantity);
  add("Shares filled", filled == null ? undefined : formatNumber(Math.abs(filled)));
  const fill = finite(row.fillPrice);
  add("Fill price", fill != null && fill > 0 ? formatMoney(fill, { digits: 2 }) : undefined);
  const fee = feeOf(row);
  add("Fees", fee == null ? undefined : formatMoney(fee, { digits: 2 }));
  return facts;
}

/**
 * An order that matches no recorded trade (#551): its own details only. A trade view would need
 * a profit, a result and an entry date the run never recorded for it.
 */
export function OrderDetailsDialog({
  symbol,
  facts,
  onClose,
}: {
  symbol: string;
  facts: OrderFact[];
  onClose: () => void;
}) {
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent className="max-w-sm" data-testid="order-details">
        <DialogHeader>
          <DialogTitle className="font-mono">{symbol} order</DialogTitle>
          <DialogDescription>No closed or open trade in this run matches this order, so only the order is shown.</DialogDescription>
        </DialogHeader>
        <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
          {facts.map((f) => (
            <div key={f.label} className="contents">
              <dt className="text-muted-foreground">{f.label}</dt>
              <dd className="text-right tabular-nums">{f.value}</dd>
            </div>
          ))}
        </dl>
      </DialogContent>
    </Dialog>
  );
}

/** An order row's fill or event time in ms: LEAN's order events carry `time` in seconds (or ms). */
export function orderTimeMs(row: Record<string, unknown>): number | null {
  // An order (not an order event) records when it was placed as `time` and when it filled as
  // `lastFillTime`; the fill is the moment its trade opened or closed.
  const raw = row.lastFillTime ?? row.time;
  if (typeof raw === "string" && raw.trim() && Number.isNaN(Number(raw))) {
    const parsed = Date.parse(raw);
    return Number.isFinite(parsed) ? parsed : null;
  }
  const n = finite(raw);
  if (n == null || n <= 0) return null;
  return n > 1e12 ? n : n * 1000;
}

const SAME_MOMENT_MS = 1000;

const SAME_PRICE = 0.005;

function sameMoment(iso: string | null | undefined, t: number): boolean {
  if (!iso) return false;
  const at = Date.parse(iso);
  return Number.isFinite(at) && Math.abs(at - t) <= SAME_MOMENT_MS;
}

function samePrice(a: number | null | undefined, b: number): boolean {
  return a != null && Number.isFinite(a) && Math.abs(a - b) <= SAME_PRICE;
}

/**
 * Of several trades one fill fits: the one whose quantity equals the order's filled quantity. When
 * the trades' quantities add up to it, they are all this order's lots (one buy opening several, or
 * one sell closing several), and the earliest opened is shown. Otherwise null.
 */
function onlyOne(candidates: ClosedTradeItem[], row: Record<string, unknown>): ClosedTradeItem | null {
  if (candidates.length === 1) return candidates[0]!;
  if (candidates.length === 0) return null;
  const qty = finite(row.fillQuantity) ?? finite(row.quantity);
  if (qty == null) return null;
  const same = (a: number, b: number) => Math.abs(Math.abs(a) - Math.abs(b)) < 1e-9;
  const sized = candidates.filter((trade) => same(trade.quantity, qty));
  if (sized.length === 1) return sized[0]!;
  const total = candidates.reduce((sum, trade) => sum + Math.abs(trade.quantity), 0);
  if (!same(total, qty)) return null;
  return [...candidates].sort((a, b) => Date.parse(a.entry_time) - Date.parse(b.entry_time) || a.id.localeCompare(b.id))[0]!;
}

/**
 * The trade an order belongs to (#560). First by its fill: a fill is recorded as the trade's entry
 * (for an order in the trade's direction) or its exit (for the opposite order), at the same time and
 * price. Lots that share one entry are told apart by their exits, so each sell opens the trade it
 * closed. When the fill fits several trades, the order's filled quantity decides (see onlyOne). Only when no fill
 * matches does the order fall back to the one trade whose entry and exit contain its time. No time,
 * no trade, or more than one trade means no match, and the order's own details are shown instead:
 * a trade is never picked by symbol alone.
 */
export function tradeForOrder(row: Record<string, unknown>, symbol: string, trades: ClosedTradeItem[]): ClosedTradeItem | null {
  const t = orderTimeMs(row);
  if (t == null) return null;
  const sym = symbol.toUpperCase();
  const inSymbol = trades.filter((trade) => trade.symbol.toUpperCase() === sym);

  const fill = finite(row.fillPrice);
  if (fill != null && fill > 0) {
    const dir = String(row.direction ?? row.Direction ?? "").toLowerCase();
    const opens = (trade: ClosedTradeItem) => sameMoment(trade.entry_time, t) && samePrice(trade.entry_price, fill);
    const closes = (trade: ClosedTradeItem) => sameMoment(trade.exit_time, t) && samePrice(trade.exit_price, fill);
    const byFill = inSymbol.filter((trade) => {
      const tradeDir = String(trade.direction ?? "").toLowerCase();
      if (dir !== "buy" && dir !== "sell") return opens(trade) || closes(trade);
      // A long trade opens with a buy and closes with a sell; a short trade the other way round.
      const sameSide = tradeDir === "short" || tradeDir === "sell" ? dir === "sell" : dir === "buy";
      return sameSide ? opens(trade) : closes(trade);
    });
    if (byFill.length > 0) return onlyOne(byFill, row);
  }

  const matches = inSymbol.filter((trade) => {
    const entry = Date.parse(trade.entry_time);
    if (!Number.isFinite(entry)) return false;
    // Only an open trade runs on with no exit; a closed trade without a usable exit matches nothing.
    const isOpen = trade.status === "OPEN" || trade.exit_time == null;
    const exit = trade.exit_time ? Date.parse(trade.exit_time) : isOpen ? Infinity : NaN;
    if (Number.isNaN(exit)) return false;
    return entry - SAME_MOMENT_MS <= t && t <= exit + SAME_MOMENT_MS;
  });
  return matches.length === 1 ? matches[0]! : null;
}
