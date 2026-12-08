/**
 * Copy for the slot headers (ADR 0054 rule 1, issue #625).
 *
 * The facts a header shows come from the Spec's slot table, served in
 * `GetSigmaRailStrategyAuthoring.slots` (`rules/slots.py`): the decision unit, the namespaces
 * rules read, the actions and what no matching rule means. The served table doesn't yet carry
 * the slot's question, plain names for namespaces or the runtime's fixed behaviour, so those
 * are kept here as copy until the Spec serves them.
 *
 * Each fixed item states what `src/sigmarail_lab/v3/runtime.py` and `allocation.py` do today,
 * with the record that decides it, or `null` when no record does yet.
 */
import type { SpecSlotText } from "../../learn/specContent";
import type { V3SlotKey } from "./v3Document";

const REPO = "https://github.com/SigmaRail/sigmarail";

/** A design record a fixed behaviour follows. */
export type SlotRecord = { label: string; href: string };

const adr = (number: string, file: string, rule?: string): SlotRecord => ({
  label: `ADR ${number}${rule ? ` rule ${rule}` : ""}`,
  href: `${REPO}/blob/main/docs/adr/${number}-${file}.md`,
});

const SLOTS_DESIGN: SlotRecord = {
  label: "Design §4.6",
  href: `${REPO}/blob/main/docs/architecture/strategy-expression-architecture.md#46-slots`,
};

/** One thing the runtime does by itself in a slot, which no rule chooses. */
export type FixedBehaviour = {
  text: string;
  /** The record that decides it; `null` shows "no record yet". */
  record: SlotRecord | null;
  /** A planned change, linked to its issue. */
  change?: { text: string; href: string };
};

/** What each slot decides, as one question (slot-authoring.md §2). */
export const SLOT_QUESTIONS: Record<V3SlotKey, string> = {
  universe: "Which stocks are eligible today?",
  alpha: "Which eligible stocks and holdings show a setup today, and which setup?",
  portfolio: "How much of each stock should the strategy hold?",
  risk: "Which open positions should be cut or protected, and should new entries pause?",
  execution: "Which order carries out each change to a position?",
};

/** Plain names for the namespaces rules read; a namespace not listed shows its own name. */
export const NAMESPACE_NAMES: Record<string, string> = {
  row: "Universe fields",
  param: "Parameters",
  def: "Definitions",
  mkt: "Market",
  regime: "Market regime",
  pos: "Position",
  cand: "Candidate",
  acct: "Account",
  order: "Order",
  sym: "Symbol",
  grp: "Group totals",
};

export const namespaceName = (ns: string): string => NAMESPACE_NAMES[ns] ?? ns;

/** The runtime's fixed behaviour per slot, as the code does it today. */
export const FIXED_BEHAVIOUR: Record<V3SlotKey, FixedBehaviour[]> = {
  universe: [
    {
      text: "A row that any matching rule excludes is left out, even when another rule includes it.",
      record: null,
    },
    {
      text: "A holding the query no longer returns keeps its row, with row.in_universe false, so later slots can still read it.",
      record: adr("0013", "portfolio-allocation"),
    },
    {
      text: "A query row the Universe rules leave out also has row.in_universe false in later slots.",
      record: null,
    },
  ],
  alpha: [
    {
      text: "An insight stays live for period_days decisions, rounded to a whole number and at least one, counting the decision that made it.",
      record: null,
    },
    {
      text: "A live insight carries over to later decisions until it expires.",
      record: null,
    },
    {
      text: "A new insight for the same symbol replaces the live one.",
      record: adr("0040", "named-setups", "2"),
    },
  ],
  portfolio: [
    {
      text: "Allocation keeps holdings first, then adds new candidates in Candidate order. Ties go to the ticker that comes first A–Z.",
      record: adr("0013", "portfolio-allocation"),
    },
    {
      text: "A raise to a holding comes after the other holdings and before new candidates. It doesn't count against max_positions.",
      record: adr("0044", "pyramid-fields", "4"),
    },
    {
      text: "A candidate whose Candidate order value is unknown goes last.",
      record: null,
    },
    {
      text: "A target above max_weight is cut to max_weight (clip), not skipped.",
      record: adr("0073", "max-weight-overflow"),
      change: { text: "Becomes your choice, clip or skip, with #636.", href: `${REPO}/issues/636` },
    },
    {
      text: "With overflow skip, the first new candidate that doesn't fit the room left is skipped, and so is every candidate after it, even smaller ones.",
      record: adr("0013", "portfolio-allocation"),
    },
  ],
  risk: [
    {
      text: "An exit_fraction cuts the Portfolio's new target by that fraction, or the position when there is no new target. A full Portfolio exit stays full.",
      record: null,
    },
    {
      text: "When set_stop changes a stop, the Risk rules that haven't matched yet run again on the new stop. Each rule matches at most once per decision.",
      record: SLOTS_DESIGN,
    },
    {
      text: "While entries are paused, targets that open a position are dropped. Exits still run.",
      record: adr("0033", "market-regime-and-drawdown-pause", "3"),
    },
    {
      text: "A pause applies from the decision that sets it. On that decision and every later one while paused, new entries are dropped and a raise to a holding is held at its current weight.",
      record: null,
    },
  ],
  execution: [
    {
      text: "A weight target becomes whole shares, rounded down: weight × equity ÷ the data date's close.",
      record: null,
    },
    {
      text: "A weight target placed as a stop or limit order is sized at its stop or limit price instead.",
      record: adr("0028", "resting-session-orders", "2"),
    },
    {
      text: "If that sizing gives zero shares or the other side, no order is placed; the decision record marks it side_changed.",
      record: adr("0050", "order-side", "3"),
    },
    {
      text: "A weight target other than 0 for a symbol with no close for the data date isn't placed; the decision record marks it unsized. Exits and share targets are placed without a price.",
      record: adr("0042", "unpriced-symbols", "3"),
    },
    {
      text: "When several rules match a target, only the first order, in priority order, is placed.",
      record: adr("0072", "execution-covers-every-side", "4"),
    },
    {
      text: "A symbol with an order still pending gets no new order at this decision.",
      record: null,
    },
  ],
};

const SLOT_NAMES: Record<V3SlotKey, string> = {
  universe: "Universe",
  alpha: "Alpha",
  portfolio: "Portfolio",
  risk: "Risk",
  execution: "Execution",
};

/** A record as Learn cites it: the ADR number, or the label for any other record. */
const learnRecord = (record: SlotRecord): string => record.label.match(/^ADR (\d{4})/)?.[1] ?? record.label;

/**
 * Learn mode's slot topics (#684), built from the same copy the slot headers show. This moves
 * to #656: once the Spec serves each slot's question and fixed behaviours (ADR 0081), Learn
 * reads them from the authoring payload and this goes.
 */
export function slotTeachingFromFacts(): SpecSlotText[] {
  return (Object.keys(SLOT_QUESTIONS) as V3SlotKey[]).map((slot) => ({
    slot,
    title: SLOT_NAMES[slot],
    question: SLOT_QUESTIONS[slot],
    fixed: FIXED_BEHAVIOUR[slot].map((item, i) => ({
      id: `${slot}.${i}`,
      text: item.change ? `${item.text} ${item.change.text}` : item.text,
      records: item.record ? [learnRecord(item.record)] : [],
    })),
  }));
}
