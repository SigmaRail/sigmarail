/**
 * A version 3 trade's decisions, read from the run's record through runFacts (ADR 0061, #1212).
 *
 * The trade window lists what each slot decided for one ticker, from the session the Alpha signal
 * behind the entry fired to the last exit, in the slot tabs' words. Everything here is picked
 * from what the run recorded; sessions where nothing changed for the ticker are left out.
 */

import {
  alphaTickerOutcome,
  decisionOutcome,
  insightSessions,
  orderPurpose,
  orderTypeWords,
  riskActions,
  universeExcludedBy,
  type AllocationDecision,
  type OrderIntentRecord,
  type OrderRecord,
  type RiskAction,
  type RuleTrace,
  type SlotRow,
  type TraceRule,
  type UniverseTrace,
} from "../runSlots/runSlotModel";
import { OUTCOME_WORDS, reasonWords, weightPct } from "../runSlots/portfolioWords";
import { formatDate, formatMoney, formatNumber, formatPercent, plural } from "../../lib/format";
import { skipReasonWords } from "../../lib/skipReasonWords";

export const DECISION_SLOTS = ["universe", "alpha", "portfolio", "risk", "execution"] as const;
export type DecisionSlot = (typeof DECISION_SLOTS)[number];

export type DecisionRows = Record<DecisionSlot, SlotRow[]>;

/** One value a rule read, as a person reads it: the field's served title and the value with its unit. */
export type ValueRead = { label: string; value: string };

/** One entry in the list: a decision on one session, or a run of identical ones. */
export type DecisionEntry = {
  slot: DecisionSlot;
  /** First and last session; equal for one session. */
  first: string;
  last: string;
  /** How many sessions the entry stands for. */
  count: number;
  sentence: string;
  reason: string | null;
  values: ValueRead[];
};

/** The words the entries borrow from the slot tabs. */
export type DecisionWords = {
  /** A rule's label, or "rule <id>". */
  rule: (slot: DecisionSlot, id: string) => string;
  /** The Risk tab's sentence for one action, without its full stop. */
  riskAction: (action: RiskAction) => string;
  /** A value the rule read, by its field path ("row.breakout_signal"). */
  valueRead: (path: string, value: unknown) => ValueRead;
};

const SLOT_ORDER: Record<DecisionSlot, number> = { universe: 0, alpha: 1, portfolio: 2, risk: 3, execution: 4 };

const bySession = (a: SlotRow, b: SlotRow) => a.session.localeCompare(b.session);
const tracesOf = (row: SlotRow): RuleTrace[] => (Array.isArray(row.traces) ? row.traces : []);
const traceFor = (row: SlotRow, ticker: string) => tracesOf(row).find((t) => t.symbol === ticker) ?? null;
const ordersOf = (row: SlotRow) => (Array.isArray(row.orders) ? row.orders : []) as Array<OrderRecord & { submitted_for?: string }>;
const intentsOf = (row: SlotRow) => (Array.isArray(row.intents) ? row.intents : []) as OrderIntentRecord[];
const listOf = (row: SlotRow, key: string) => (Array.isArray(row[key]) ? row[key] : []) as Array<Record<string, unknown>>;
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
const money = (v: number | null) => formatMoney(v, { digits: 2 });
const day = (iso: string | null | undefined) => formatDate(iso ? iso.slice(0, 10) : iso);

// -- Where the list starts ------------------------------------------------------------------

export type TradeEntry = {
  /** The session whose Execution decision placed the opening order. */
  session: string;
  /** The setup the opening order carries (ADR 0040). */
  setup: string | null;
};

/**
 * The decision that opened the position: the latest Execution row on or before the first fill
 * whose intents hold an opening order for the ticker. Null when the record holds none.
 */
export function findEntry(executionRows: SlotRow[], ticker: string, firstFill: string): TradeEntry | null {
  const rows = [...executionRows].sort(bySession).filter((r) => r.session <= firstFill);
  for (let i = rows.length - 1; i >= 0; i -= 1) {
    const row = rows[i]!;
    const intent = intentsOf(row).find(
      (it) => it.symbol === ticker && orderPurpose({ tag: it.tag, quantity: it.quantity }, it)?.kind === "open",
    );
    if (!intent) continue;
    let setup = intent.reason?.setup ?? null;
    if (setup == null) {
      // The order record carries the setup too; it sits on the row of the session it was placed for.
      const order = rows
        .slice(i)
        .flatMap(ordersOf)
        .find((o) => o.symbol === ticker && (o.tag ?? "") === (intent.tag ?? ""));
      setup = order?.setup ?? null;
    }
    return { session: row.session, setup };
  }
  return null;
}

/** The latest session before `session` among the rows, or null. */
export function sessionBefore(rows: SlotRow[], session: string): string | null {
  const before = rows.map((r) => r.session).filter((s) => s < session).sort();
  return before.length ? before[before.length - 1]! : null;
}

/**
 * Where the list starts (Architect, #1212): the latest session on or before the entry session whose
 * Alpha trace for the ticker has a matched rule with an insight, when that insight's setup is the
 * opening order's setup. The runtime gives an entry the setup of the ticker's live insight, and a
 * new insight replaces the live one, so that is the signal it acted on. Otherwise, the session
 * before the entry. Rules only listed as also true were not matched and don't count.
 */
export function startSession(alphaRows: SlotRow[], ticker: string, entry: TradeEntry): string {
  const rows = [...alphaRows].sort(bySession).filter((r) => r.session <= entry.session);
  const fallback = sessionBefore(rows, entry.session) ?? entry.session;
  for (let i = rows.length - 1; i >= 0; i -= 1) {
    const trace = traceFor(rows[i]!, ticker);
    const insight = (trace?.rules ?? [])
      .filter((r) => r.status === "matched")
      .flatMap((r) => r.effects ?? [])
      .find((e) => e.kind === "insight");
    if (!insight) continue;
    return entry.setup != null && insight.setup === entry.setup ? rows[i]!.session : fallback;
  }
  return fallback;
}

// -- The entries ----------------------------------------------------------------------------

type Raw = {
  slot: DecisionSlot;
  session: string;
  /** The row's place among its slot's rows, so only neighbouring sessions group. */
  index: number;
  sentence: string;
  reason: string | null;
  values: ValueRead[];
  /** False for an entry that never groups with another. */
  groups?: boolean;
};

export type TradeWindow = {
  ticker: string;
  /** First session listed. */
  start: string;
  /** Last session listed; null for a position still open at the run's end. */
  end: string | null;
  /** The session whose decision opened the position; Alpha signals after it are repeats while held. */
  entry: string;
};

function valuesOf(rule: TraceRule | undefined, words: DecisionWords): ValueRead[] {
  const read = (rule as (TraceRule & { read?: Record<string, unknown> }) | undefined)?.read;
  if (!read || typeof read !== "object") return [];
  return Object.entries(read).map(([path, value]) => words.valueRead(path, value));
}

function listWords(items: string[]): string {
  if (items.length <= 1) return items.join("");
  return `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}

function unknownEntries(slot: DecisionSlot, row: SlotRow, index: number, trace: RuleTrace | null, words: DecisionWords): Raw[] {
  return (trace?.rules ?? [])
    .filter((r) => r.status === "unknown")
    .map((r) => ({
      slot,
      session: row.session,
      index,
      sentence: `${capital(words.rule(slot, r.id))} could not be decided: ${listWords(
        (r.unknown ?? []).map((path) => words.valueRead(path, null).label),
      )} had no value on this session.`,
      reason: null,
      values: [],
    }));
}

function skippedEntry(slot: DecisionSlot, row: SlotRow, index: number): Raw {
  const reason = (row.skipped ?? "").trim();
  return {
    slot,
    session: row.session,
    index,
    sentence: reason
      ? `The strategy decided nothing on this session: ${skipReasonWords(reason, "backtest")}.`
      : "The strategy decided nothing on this session; no reason was recorded.",
    reason: null,
    values: [],
  };
}

type Member = "in" | "excluded" | "absent";

function membership(trace: UniverseTrace | null): Member {
  if (!trace) return "absent";
  return trace.included ? "in" : "excluded";
}

function universeEntries(rows: SlotRow[], baseline: SlotRow | null, w: TradeWindow, words: DecisionWords): Raw[] {
  const out: Raw[] = [];
  let before: Member | null = baseline ? membership(traceFor(baseline, w.ticker) as UniverseTrace | null) : null;
  rows.forEach((row, index) => {
    if (row.skipped != null) return;
    const trace = traceFor(row, w.ticker) as UniverseTrace | null;
    const now = membership(trace);
    if (before != null && (before === "in") !== (now === "in")) {
      const base = { slot: "universe" as const, session: row.session, index, reason: null };
      if (now === "in") {
        const rule = trace!.rules?.find((r) => r.status === "matched" && (r.effects ?? []).some((e) => e.kind === "include")) ??
          trace!.rules?.find((r) => r.status === "matched");
        out.push({ ...base, sentence: rule ? `Entered the Universe, by ${words.rule("universe", rule.id)}.` : "Entered the Universe: in the query's results.", values: valuesOf(rule, words) });
      } else if (now === "absent") {
        out.push({ ...base, sentence: "Left the Universe: no longer in the query's results.", values: [] });
      } else {
        const by = universeExcludedBy(trace!);
        const rule = by ? trace!.rules.find((r) => r.id === by) : undefined;
        out.push({
          ...base,
          sentence: by ? `Left the Universe, by ${words.rule("universe", by)}.` : "Left the Universe: no include rule matched.",
          values: valuesOf(rule, words),
        });
      }
    }
    out.push(...unknownEntries("universe", row, index, trace, words));
    before = now;
  });
  return out;
}

type Signal = { direction: string; setup: string | null };

function alphaEntries(rows: SlotRow[], w: TradeWindow, words: DecisionWords): Raw[] {
  const out: Raw[] = [];
  // The signal the entry acted on: the latest listed on or before the entry session. After the
  // entry, only a signal with its direction and setup is a repeat; a new insight replaces the
  // live one (ADR 0040), so any other is listed as its own entry.
  let entrySignal: Signal | null = null;
  let repeats: Raw & { last: string; count: number } | null = null;
  rows.forEach((row, index) => {
    const trace = traceFor(row, w.ticker);
    if (!trace) return;
    const outcome = alphaTickerOutcome(trace);
    if (outcome.signalRule && outcome.insight) {
      const direction = outcome.insight.direction ?? "";
      const setup = outcome.insight.setup ?? null;
      if (row.session <= w.entry) entrySignal = { direction, setup };
      const held = row.session > w.entry;
      if (held && entrySignal && entrySignal.direction === direction && entrySignal.setup === setup) {
        if (repeats) {
          repeats.last = row.session;
          repeats.count += 1;
        } else {
          repeats = { slot: "alpha", session: row.session, index, sentence: "Signalled again while held.", reason: null, values: [], groups: false, last: row.session, count: 1 };
          out.push(repeats);
        }
      } else {
        if (held) repeats = null;
        const sessions = outcome.insight.period_days != null ? plural(insightSessions(outcome.insight.period_days), "session") : null;
        out.push({
          slot: "alpha",
          session: row.session,
          index,
          sentence: `Signal ${direction}${sessions ? ` for ${sessions}` : ""}, by ${words.rule("alpha", outcome.signalRule)}.`,
          reason: null,
          values: valuesOf(trace.rules.find((r) => r.id === outcome.signalRule), words),
        });
      }
    }
    out.push(...unknownEntries("alpha", row, index, trace, words));
  });
  return out;
}

function portfolioEntries(rows: SlotRow[], w: TradeWindow, words: DecisionWords): Raw[] {
  const out: Raw[] = [];
  rows.forEach((row, index) => {
    const allocation = (row.allocation ?? null) as { decisions?: AllocationDecision[] } | null;
    // The allocation can record the ticker more than once (capped, then scaled); as on the
    // Portfolio tab, its last decision is where it ended up.
    const d = (allocation?.decisions ?? []).filter((x) => x.symbol === w.ticker).pop();
    const outcome = d && d.status !== "kept" ? decisionOutcome(d.status, d.weight) : null;
    if (d && outcome) {
      const weighted = outcome !== "skipped" && outcome !== "exited" && typeof d.weight === "number";
      out.push({
        slot: "portfolio",
        session: row.session,
        index,
        sentence: weighted ? `${OUTCOME_WORDS[outcome]} at ${weightPct(d.weight)} of equity.` : `${OUTCOME_WORDS[outcome]}.`,
        reason: d.reason ? `${capital(reasonWords(d.reason))}.` : null,
        values: [],
      });
    }
    out.push(...unknownEntries("portfolio", row, index, traceFor(row, w.ticker), words));
  });
  return out;
}

function riskEntries(rows: SlotRow[], w: TradeWindow, words: DecisionWords): Raw[] {
  const out: Raw[] = [];
  rows.forEach((row, index) => {
    const trace = traceFor(row, w.ticker);
    if (!trace) return;
    for (const action of riskActions(trace)) {
      out.push({
        slot: "risk",
        session: row.session,
        index,
        sentence: `${words.riskAction(action)}.`,
        reason: null,
        values: valuesOf(trace.rules.find((r) => r.id === action.rule), words),
      });
    }
    out.push(...unknownEntries("risk", row, index, trace, words));
  });
  return out;
}

type OrderEvent = { time?: string | null; status?: string | null; message?: string | null };

function lastEvent(order: OrderRecord, status?: string): OrderEvent | null {
  const events = (Array.isArray(order.events) ? order.events : []) as OrderEvent[];
  const matching = status ? events.filter((e) => e.status === status) : events;
  return matching.length ? matching[matching.length - 1]! : null;
}

function orderReason(order: OrderRecord & { submitted_for?: string }, rowSession: string): string | null {
  const qty = Math.abs(order.quantity);
  const filledQty = num(order.fill_quantity);
  switch (order.status) {
    case "filled": {
      const when = lastEvent(order, "filled")?.time ?? rowSession;
      return `Filled ${formatNumber(Math.abs(filledQty ?? qty))} at ${money(num(order.fill_price))} on ${day(when)}; fees ${money(num(order.fees) ?? 0)}.`;
    }
    case "partially_filled":
      return `Partly filled: ${formatNumber(Math.abs(filledQty ?? 0))} of ${formatNumber(qty)} shares at ${money(num(order.fill_price))}.`;
    case "pending":
      return "Not filled by the end of the run.";
    case "canceled":
      return order.expired
        ? `Expired: not filled by the close of ${day(order.submitted_for ?? rowSession)}.`
        : `Canceled on ${day(lastEvent(order, "canceled")?.time ?? rowSession)}.`;
    case "rejected": {
      const message = (lastEvent(order, "rejected")?.message ?? lastEvent(order)?.message ?? "").trim();
      return message ? `Rejected: ${message.replace(/\.$/, "")}.` : "Rejected.";
    }
    default:
      return null;
  }
}

const UNSIZED_WEIGHT = "no price for the data date to convert a weight to shares";
const UNSIZED_PART_EXIT = `${UNSIZED_WEIGHT}; exit_fraction sized from the position instead`;
const UNSIZED_RULE = /^rule (\S+) matched, but an order price is unknown$/;

function executionEntries(rows: SlotRow[], w: TradeWindow, words: DecisionWords): Raw[] {
  const out: Raw[] = [];
  rows.forEach((row, index) => {
    for (const order of ordersOf(row)) {
      if (order.symbol !== w.ticker) continue;
      // The decision that placed it: the latest row on or before this one with the same intent.
      let at = index;
      let intent: OrderIntentRecord | null = null;
      for (let i = index; i >= 0 && !intent; i -= 1) {
        intent = intentsOf(rows[i]!).find((it) => it.symbol === order.symbol && (it.tag ?? "") === (order.tag ?? "")) ?? null;
        if (intent) at = i;
      }
      const purpose = orderPurpose(order, intent);
      const type = orderTypeWords(order.order_type);
      out.push({
        slot: "execution",
        session: rows[at]!.session,
        index: at,
        sentence: `${purpose ? purpose.words : `${order.quantity < 0 ? "Sell" : "Buy"} ${plural(Math.abs(order.quantity), "share")}`}, ${type.charAt(0).toLowerCase()}${type.slice(1)}.`,
        reason: orderReason(order, row.session),
        values: [],
      });
    }
    for (const u of listOf(row, "unsized")) {
      if (u.symbol !== w.ticker) continue;
      const reason = String(u.reason ?? "");
      const rule = UNSIZED_RULE.exec(reason);
      const sentence =
        reason === UNSIZED_WEIGHT
          ? `Not placed: no close on ${day(row.data_through ?? row.session)} to turn the weight into shares.`
          : reason === UNSIZED_PART_EXIT
            ? `Part exit sized from the shares held: no close on ${day(row.data_through ?? row.session)} to size it from the target weight.`
          : rule
            ? `Not placed: ${words.rule("execution", rule[1]!)} matched, but its order price had no value.`
            : null;
      if (sentence) out.push({ slot: "execution", session: row.session, index, sentence, reason: null, values: [] });
    }
    for (const s of listOf(row, "side_changed")) {
      if (s.symbol !== w.ticker) continue;
      const side = s.side === "sell" ? "sell" : "buy";
      const other = side === "buy" ? "sell" : "buy";
      const shares = num(s.shares) ?? 0;
      const effect = traceFor(row, w.ticker)
        ?.rules.find((r) => r.id === s.rule)
        ?.effects?.find((e) => e.kind === "order");
      const kind = effect ? (effect.stop != null ? "stop" : "limit") : null;
      out.push({
        slot: "execution",
        session: row.session,
        index,
        sentence: `Not placed: sized at the ${money(num(s.price))}${kind ? ` ${kind}` : ""} price, the target came to ${
          shares === 0 ? "no shares" : `a ${other} instead of a ${side}`
        }.`,
        reason: null,
        values: [],
      });
    }
    out.push(...unknownEntries("execution", row, index, traceFor(row, w.ticker), words));
  });
  return out;
}

const keyOf = (r: Raw) => JSON.stringify([r.slot, r.sentence, r.reason, r.values]);

/** Identical entries on neighbouring sessions of one slot become one entry with a date range and a count. */
function grouped(raws: Raw[]): DecisionEntry[] {
  const out: Array<DecisionEntry & { lastIndex: number }> = [];
  const open = new Map<string, DecisionEntry & { lastIndex: number }>();
  for (const r of raws) {
    const preset = r as Raw & { last?: string; count?: number };
    if (r.groups === false) {
      out.push({ slot: r.slot, first: r.session, last: preset.last ?? r.session, count: preset.count ?? 1, sentence: r.sentence, reason: r.reason, values: r.values, lastIndex: -1 });
      continue;
    }
    const key = keyOf(r);
    const group = open.get(key);
    if (group && group.lastIndex === r.index - 1) {
      group.last = r.session;
      group.count += 1;
      group.lastIndex = r.index;
      continue;
    }
    const entry = { slot: r.slot, first: r.session, last: r.session, count: 1, sentence: r.sentence, reason: r.reason, values: r.values, lastIndex: r.index };
    open.set(key, entry);
    out.push(entry);
  }
  return out.map(({ lastIndex: _lastIndex, ...entry }) => entry);
}

/**
 * The ticker's entries in session order, Universe to Execution within a session. Rows outside the
 * window are left out, except the Universe row before it, which tells whether the ticker entered.
 * A session the strategy skipped is listed once, under the first slot that recorded it.
 */
export function decisionEntries(rows: DecisionRows, w: TradeWindow, words: DecisionWords): DecisionEntry[] {
  const inWindow = (r: SlotRow) => r.session >= w.start && (w.end == null || r.session <= w.end);
  const skipped = new Set<string>();
  const all: DecisionEntry[] = [];
  for (const slot of DECISION_SLOTS) {
    const sorted = [...rows[slot]].sort(bySession);
    const shown = sorted.filter(inWindow);
    const skips: Raw[] = [];
    shown.forEach((row, index) => {
      if (row.skipped == null || skipped.has(row.session)) return;
      skipped.add(row.session);
      skips.push(skippedEntry(slot, row, index));
    });
    let raws: Raw[];
    if (slot === "universe") {
      // The last decided row before the window, so a skipped session doesn't hide an entry on the start.
      const before = sorted.filter((r) => r.session < w.start && r.skipped == null);
      raws = universeEntries(shown, before.length ? before[before.length - 1]! : null, w, words);
    } else if (slot === "alpha") raws = alphaEntries(shown, w, words);
    else if (slot === "portfolio") raws = portfolioEntries(shown, w, words);
    else if (slot === "risk") raws = riskEntries(shown, w, words);
    else raws = executionEntries(shown, w, words);
    const ordered = [...raws, ...skips].sort((a, b) => a.session.localeCompare(b.session) || (a.index - b.index));
    all.push(...grouped(ordered));
  }
  return all
    .map((entry, seq) => ({ entry, seq }))
    .sort((a, b) => a.entry.first.localeCompare(b.entry.first) || SLOT_ORDER[a.entry.slot] - SLOT_ORDER[b.entry.slot] || a.seq - b.seq)
    .map(({ entry }) => entry);
}

// -- Values a rule read ---------------------------------------------------------------------

/** A value in its field's unit ("yes", "$138.06", "3.00", "12 sessions"); "no value" when it had none. */
export function valueWords(value: unknown, unit: string | null | undefined): string {
  if (value == null) return "no value";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value !== "number") return unit === "date" ? formatDate(String(value)) : String(value);
  switch (unit) {
    case "price":
    case "dollars":
    case "reporting_currency":
      return formatMoney(value, { digits: 2 });
    case "dollars_millions":
      return `${formatMoney(value, { digits: 1 })} million`;
    case "fraction":
      return formatPercent(value, { digits: 2 });
    case "percent":
      return `${formatNumber(value, { digits: 2 })}%`;
    case "shares":
      return plural(value, "share");
    case "sessions":
      return plural(value, "session");
    case "calendar_days":
      return plural(value, "day");
    case "count":
    case "percentile":
      return formatNumber(value, { digits: Number.isInteger(value) ? 0 : 1 });
    default:
      return formatNumber(value, { digits: 2 });
  }
}
