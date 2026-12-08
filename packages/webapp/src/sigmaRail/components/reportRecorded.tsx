import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@sb/webapp-core/components/ui/dialog";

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

export function orderFacts(row: Record<string, unknown>, timeStr: string, dir: string): OrderFact[] {
  const facts: OrderFact[] = [];
  const add = (label: string, value: string | undefined) => {
    if (value != null && value !== "" && value !== "—") facts.push({ label, value });
  };
  add("Time", timeStr);
  add("Direction", dir === "—" ? undefined : dir.toUpperCase());
  const status = row.status ?? row.Status;
  add("Status", status == null ? undefined : String(status));
  const type = row.type ?? row.Type;
  add("Order type", type == null ? undefined : String(type));
  const qty = finite(row.quantity);
  add("Quantity", qty == null ? undefined : qty.toLocaleString());
  const filled = finite(row.fillQuantity);
  add("Filled quantity", filled == null ? undefined : filled.toLocaleString());
  const fill = finite(row.fillPrice);
  add("Fill price", fill != null && fill > 0 ? `$${fill.toFixed(2)}` : undefined);
  const fee = feeOf(row);
  add("Fees", fee == null ? undefined : `$${fee.toFixed(2)}`);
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
