import type { OrderEventWithCosts } from "../../lib/costWords";
/**
 * What a version 3 run's slot tabs show, read from runFacts rows (ADR 0061 rule 4, issue #330).
 *
 * Everything here is counted or picked from what the run recorded: rule traces, allocation
 * decisions and the account after each session. Reasons are the recorded text; nothing is
 * inferred. A rule trace is `{symbol, rules: [{id, status, unknown, skipped, effects, read?}],
 * stopped_by, also_true?}` (sigmarail_lab.v3.runtime); a rule status is matched, false,
 * unknown or skipped (sigmarail_spec.rules.rule).
 */

export type RuleStatus = "matched" | "false" | "unknown" | "skipped";

export type TraceEffect = { kind: string; [key: string]: unknown };

export type TraceRule = {
  id: string;
  status: RuleStatus | string;
  unknown?: string[];
  skipped?: string | null;
  effects?: TraceEffect[];
};

export type RuleTrace = {
  symbol: string;
  rules: TraceRule[];
  stopped_by?: string | null;
  /** Rules a terminal effect stopped whose condition was also true (ADR 0040). */
  also_true?: string[];
};

export type SlotRow = {
  session: string;
  data_through?: string | null;
  /** Why the session decided nothing, as recorded. */
  skipped?: string | null;
  traces?: RuleTrace[];
  [key: string]: unknown;
};

const asTraces = (row: SlotRow): RuleTrace[] => (Array.isArray(row.traces) ? row.traces : []);

/** The rules in the order they first appear across the rows' traces. */
export function ruleIds(rows: SlotRow[]): string[] {
  const seen = new Set<string>();
  for (const row of rows) for (const trace of asTraces(row)) for (const rule of trace.rules ?? []) seen.add(rule.id);
  return [...seen];
}

export type AlphaSessionSummary = {
  session: string;
  skipped: string | null;
  traced: number;
  /** How many tickers each rule matched for. */
  fired: Record<string, number>;
  /** Tickers no rule matched for: no new insight (ADR 0006). */
  noMatch: number;
  /** Tickers where a matched rule shadowed another true one (also_true). */
  shadowed: number;
};

export function alphaSessionSummary(row: SlotRow): AlphaSessionSummary {
  const fired: Record<string, number> = {};
  let noMatch = 0;
  let shadowed = 0;
  for (const trace of asTraces(row)) {
    const matched = (trace.rules ?? []).filter((r) => r.status === "matched");
    for (const rule of matched) fired[rule.id] = (fired[rule.id] ?? 0) + 1;
    if (!matched.length) noMatch += 1;
    if (trace.also_true?.length) shadowed += 1;
  }
  return { session: row.session, skipped: row.skipped ?? null, traced: asTraces(row).length, fired, noMatch, shadowed };
}

export type AlphaTickerOutcome = {
  symbol: string;
  /** The rule whose insight is the signal: the terminal rule, or else the last rule that matched. */
  signalRule: string | null;
  /** The insight's recorded fields, when the signal rule produced one. */
  insight: { direction?: string; period_days?: number; setup?: string | null; confidence?: number | null; weight?: number | null } | null;
  /** Rules the signal rule shadowed whose condition was also true. */
  alsoTrue: string[];
  /** Rules that could not be decided, with the paths that had no value. */
  unknown: Array<{ id: string; paths: string[] }>;
};

export function alphaTickerOutcome(trace: RuleTrace): AlphaTickerOutcome {
  const rules = trace.rules ?? [];
  const matched = rules.filter((r) => r.status === "matched");
  const signal =
    (trace.stopped_by ? rules.find((r) => r.id === trace.stopped_by) : undefined) ??
    [...matched].reverse().find((r) => (r.effects ?? []).some((e) => e.kind === "insight")) ??
    matched[matched.length - 1];
  const effect = signal?.effects?.find((e) => e.kind === "insight");
  return {
    symbol: trace.symbol,
    signalRule: signal?.id ?? null,
    insight: effect
      ? {
          direction: typeof effect.direction === "string" ? effect.direction : undefined,
          period_days: typeof effect.period_days === "number" ? effect.period_days : undefined,
          setup: typeof effect.setup === "string" ? effect.setup : null,
          confidence: typeof effect.confidence === "number" ? effect.confidence : null,
          weight: typeof effect.weight === "number" ? effect.weight : null,
        }
      : null,
    alsoTrue: trace.also_true ?? [],
    unknown: rules.filter((r) => r.status === "unknown").map((r) => ({ id: r.id, paths: r.unknown ?? [] })),
  };
}

/** An allocation decision as recorded (sigmarail_lab.v3.allocation.Decision). */
export type AllocationDecision = {
  symbol: string;
  status: string;
  weight: number;
  reason: string;
  held?: number | null;
  requested?: number | null;
  limit?: string | null;
  group?: Record<string, unknown> | null;
};

export type Outcome = "taken" | "held" | "scaled" | "skipped" | "exited";

// The allocation records kept, retargeted and increased only for a position already held
// (ADR 0013, ADR 0044), so all three are Held; Taken is a new entry, which is "added" (#535).
const OUTCOMES: Record<string, Outcome> = {
  added: "taken",
  kept: "held",
  increased: "held",
  retargeted: "held",
  scaled: "scaled",
  clipped: "scaled",
  capped_max_weight: "scaled",
  capped_room: "scaled",
  skipped: "skipped",
  exited: "exited",
};

/**
 * Taken, held, scaled, skipped or exited, from the recorded decision status; null for a status this
 * UI doesn't know. A holding retargeted to weight 0 is sold in full, so it is Exited (#535).
 */
export function decisionOutcome(status: string, weight?: number | null): Outcome | null {
  if (status === "retargeted" && typeof weight === "number" && weight <= 0) return "exited";
  return OUTCOMES[status] ?? null;
}

export type PortfolioSessionSummary = {
  session: string;
  skipped: string | null;
  decisions: number;
  outcomes: Record<Outcome, number>;
  /** The largest target weight, the run's concentration in this session. */
  largestTarget: { symbol: string; weight: number } | null;
  targets: number;
};

export function portfolioSessionSummary(row: SlotRow): PortfolioSessionSummary {
  const allocation = (row.allocation ?? null) as { decisions?: AllocationDecision[]; targets?: Record<string, number> } | null;
  const outcomes: Record<Outcome, number> = { taken: 0, held: 0, scaled: 0, skipped: 0, exited: 0 };
  // One outcome per candidate: a symbol can be recorded more than once (capped to max_weight,
  // then scaled), and its last decision is where it ended up.
  const last = new Map<string, AllocationDecision>();
  for (const d of allocation?.decisions ?? []) last.set(d.symbol, d);
  for (const d of last.values()) {
    const o = decisionOutcome(d.status, d.weight);
    if (o) outcomes[o] += 1;
  }
  let largestTarget: PortfolioSessionSummary["largestTarget"] = null;
  const targets = Object.entries(allocation?.targets ?? {});
  for (const [symbol, weight] of targets) {
    if (typeof weight === "number" && (!largestTarget || weight > largestTarget.weight)) largestTarget = { symbol, weight };
  }
  return {
    session: row.session,
    skipped: row.skipped ?? null,
    decisions: allocation?.decisions?.length ?? 0,
    outcomes,
    largestTarget,
    targets: targets.length,
  };
}

/** The account after a session closed, from the overview view. */
export type AccountRow = {
  session: string;
  cash: number | null;
  equity: number | null;
  exposure: number | null;
  drawdown: number | null;
};

export function accountRow(row: Record<string, unknown>): AccountRow {
  const account = (row.account ?? null) as Record<string, unknown> | null;
  const decision = (row.decision ?? null) as Record<string, unknown> | null;
  const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  return {
    session: String(row.session),
    cash: num(account?.cash),
    equity: num(account?.equity),
    exposure: num(account?.exposure),
    drawdown: num(decision?.drawdown),
  };
}

// -- Universe -----------------------------------------------------------------------------

/** A Universe trace adds whether the row ended up a member (include matched, no exclude). */
export type UniverseTrace = RuleTrace & { included?: boolean };

export type UniverseSessionSummary = {
  session: string;
  skipped: string | null;
  rows: number;
  members: string[];
  /** Members not in the previous loaded session; null for the first loaded session. */
  entered: string[] | null;
  /** Previous members no longer in; null for the first loaded session. */
  left: string[] | null;
  /** (entries + exits) / (previous members + members), or null without a previous session. */
  turnover: number | null;
};

/**
 * Members per session, and what changed from the session before, derived here from the
 * recorded `included` flags (#330): the record holds each session's members, not the changes.
 */
export function universeSummaries(rows: SlotRow[]): UniverseSessionSummary[] {
  let previous: Set<string> | null = null;
  return rows.map((row) => {
    const traces = asTraces(row) as UniverseTrace[];
    const members = traces.filter((t) => t.included).map((t) => t.symbol);
    const now = new Set(members);
    let entered: string[] | null = null;
    let left: string[] | null = null;
    let turnover: number | null = null;
    // A skipped session decided nothing: it has no members to compare.
    if (previous && row.skipped == null) {
      const prev: Set<string> = previous;
      entered = members.filter((s) => !prev.has(s));
      left = [...prev].filter((s) => !now.has(s)).sort();
      const base = prev.size + now.size;
      turnover = base ? (entered.length + left.length) / base : 0;
    }
    if (row.skipped == null) previous = now;
    return { session: row.session, skipped: row.skipped ?? null, rows: traces.length, members, entered, left, turnover };
  });
}

/** The Universe rule that left a row out: the matched rule with an exclude effect, else null (no include matched). */
export function universeExcludedBy(trace: UniverseTrace): string | null {
  const rule = trace.rules?.find((r) => r.status === "matched" && (r.effects ?? []).some((e) => e.kind === "exclude"));
  return rule?.id ?? null;
}

// -- Risk -----------------------------------------------------------------------------------

export type StopInForce = { symbol: string; stop: number | null; rule: string | null };

export type RiskAction =
  | { kind: "exit"; rule: string; fraction: number | null }
  | { kind: "set_stop"; rule: string; price: number | null }
  | { kind: "cooldown"; rule: string; sessions: number | null }
  | { kind: "pause_entries"; rule: string; days: number | null };

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** What each matched Risk rule did for a held position, from its recorded effects. */
export function riskActions(trace: RuleTrace): RiskAction[] {
  const out: RiskAction[] = [];
  for (const rule of trace.rules ?? []) {
    if (rule.status !== "matched") continue;
    for (const e of rule.effects ?? []) {
      if (e.kind === "exit") out.push({ kind: "exit", rule: rule.id, fraction: null });
      else if (e.kind === "exit_fraction") out.push({ kind: "exit", rule: rule.id, fraction: num(e.fraction) });
      else if (e.kind === "set_stop") out.push({ kind: "set_stop", rule: rule.id, price: num(e.price) });
      else if (e.kind === "cooldown") out.push({ kind: "cooldown", rule: rule.id, sessions: num(e.sessions) });
      else if (e.kind === "pause_entries") out.push({ kind: "pause_entries", rule: rule.id, days: num(e.days) });
    }
  }
  return out;
}

export type RiskSessionSummary = {
  session: string;
  skipped: string | null;
  held: number;
  traced: number;
  stops: number;
  exits: number;
  stopChanges: number;
};

const heldOf = (row: SlotRow) =>
  row.positions && typeof row.positions === "object" ? Object.keys(row.positions as Record<string, unknown>) : [];

export function riskSessionSummary(row: SlotRow): RiskSessionSummary {
  const traces = asTraces(row);
  const actions = traces.flatMap(riskActions);
  const stops = (Array.isArray(row.stops) ? row.stops : []) as StopInForce[];
  return {
    session: row.session,
    skipped: row.skipped ?? null,
    held: heldOf(row).length,
    traced: traces.length,
    stops: stops.filter((s) => s.stop != null).length,
    exits: actions.filter((a) => a.kind === "exit").length,
    stopChanges: actions.filter((a) => a.kind === "set_stop").length,
  };
}

export type RiskRuleTotals = { rule: string; exits: number; stopChanges: number; other: number };

/** Exits and stop changes per Risk rule across the loaded sessions, in rule order. */
export function riskRuleTotals(rows: SlotRow[]): RiskRuleTotals[] {
  const totals = new Map<string, RiskRuleTotals>(ruleIds(rows).map((id) => [id, { rule: id, exits: 0, stopChanges: 0, other: 0 }]));
  for (const row of rows) {
    for (const action of asTraces(row).flatMap(riskActions)) {
      const t = totals.get(action.rule) ?? { rule: action.rule, exits: 0, stopChanges: 0, other: 0 };
      if (action.kind === "exit") t.exits += 1;
      else if (action.kind === "set_stop") t.stopChanges += 1;
      else t.other += 1;
      totals.set(action.rule, t);
    }
  }
  return [...totals.values()];
}

/**
 * Whether these sessions show a strategy without Risk rules. With rules, every position held
 * when a session's decision starts is traced; a row's `positions` are those held after it
 * closed, so the previous row's say what the next decision started with. Positions held into a
 * decision with no trace anywhere mean there are none.
 */
export function noRiskRules(rows: SlotRow[]): boolean {
  const heldIntoDecision = rows.some((r, i) => i > 0 && r.skipped == null && heldOf(rows[i - 1]!).length > 0);
  const anyTrace = rows.some((r) => asTraces(r).length > 0);
  return heldIntoDecision && !anyTrace;
}

/** A skipped session's recorded reason, or that none was recorded (#566). */
export function skippedReason(skipped: string): string {
  const text = skipped.trim();
  if (!text) return "reason not recorded";
  // The runtime's words for a data date with no captured universe rows (#871).
  const noUniverse = /^no captured universe for (\S+)$/.exec(text);
  if (noUniverse) {
    return `the run had no universe rows for ${noUniverse[1]}, so there was nothing to choose from. This usually means that day's data wasn't loaded when the run was set up; a run ending a day earlier avoids it`;
  }
  return text;
}

// -- Execution --------------------------------------------------------------------------------

/** An order as the run recorded it (sigmarail_lab.v3.lean_algorithm). */
export type OrderRecord = {
  order_id: number;
  symbol: string;
  quantity: number;
  order_type: string;
  tag?: string;
  setup?: string | null;
  status: string;
  fill_price?: number | null;
  fill_quantity?: number | null;
  fees?: number | null;
  limit?: number;
  stop?: number;
  attach_stop?: number;
  expired?: boolean;
  entry_order_id?: number | null;
  /** Each fill, with its costs block when the run recorded one (ADR 0046, #865). */
  events?: OrderEventWithCosts[] | null;
};

/** An order Execution decided to place (OrderIntent). */
export type OrderIntentRecord = {
  symbol: string;
  quantity: number;
  order_type: string;
  tag?: string;
  reason?: { target_weight?: number | null; target_quantity?: number | null; setup?: string | null };
  limit?: number;
  stop?: number;
  attach_stop?: number;
};

export type NotPlaced = { symbol: string; why: string };

export type ExecutionSessionSummary = {
  session: string;
  skipped: string | null;
  intents: number;
  orders: number;
  filled: number;
  partly: number;
  canceled: number;
  rejected: number;
  pending: number;
  fees: number;
  notPlaced: number;
};

const ordersOf = (row: SlotRow) => (Array.isArray(row.orders) ? row.orders : []) as OrderRecord[];
const intentsOf = (row: SlotRow) => (Array.isArray(row.intents) ? row.intents : []) as OrderIntentRecord[];

export function executionSessionSummary(row: SlotRow): ExecutionSessionSummary {
  const orders = ordersOf(row);
  const count = (status: string) => orders.filter((o) => o.status === status).length;
  return {
    session: row.session,
    skipped: row.skipped ?? null,
    intents: intentsOf(row).length,
    orders: orders.length,
    filled: count("filled"),
    partly: count("partially_filled"),
    canceled: count("canceled"),
    rejected: count("rejected"),
    pending: count("pending"),
    fees: orders.reduce((sum, o) => sum + (num(o.fees) ?? 0), 0),
    notPlaced: notPlaced(row).length,
  };
}

/** Targets Execution could not place, with the recorded reason or the recorded figures. */
export function notPlaced(row: SlotRow): NotPlaced[] {
  const out: NotPlaced[] = [];
  for (const u of (Array.isArray(row.unsized) ? row.unsized : []) as Array<Record<string, unknown>>) {
    out.push({ symbol: String(u.symbol), why: String(u.reason ?? "not sized") });
  }
  for (const s of (Array.isArray(row.side_changed) ? row.side_changed : []) as Array<Record<string, unknown>>) {
    out.push({
      symbol: String(s.symbol),
      why: `rule ${String(s.rule)}: a ${String(s.side)} decided, but at ${String(s.price)} the target gives ${String(s.shares)} shares, so none was placed`,
    });
  }
  return out;
}

/** The rule an order came from, read from its recorded tag (`v3:<rule>`, `v3:attach_stop:<order>`). */
export function orderOrigin(
  order: Pick<OrderRecord, "tag" | "entry_order_id">,
  ruleName: (id: string) => string = (id) => `rule ${id}`,
): string | null {
  const tag = order.tag ?? "";
  const stop = /^v3:attach_stop:(.+)$/.exec(tag);
  if (stop) return stop[1]!.startsWith("restored-") ? "protective stop, restored after a restart" : `protective stop for order ${stop[1]}`;
  const rule = /^v3:(.+)$/.exec(tag);
  return rule ? ruleName(rule[1]!) : null;
}

const ORDER_TYPE_WORDS: Record<string, string> = {
  moo: "Market on open",
  moc: "Market on close",
  market: "Market",
  limit_day: "Limit, for the day",
  stop_day: "Stop, for the day",
  stop_limit_day: "Stop limit, for the day",
  stop: "Stop",
  limit: "Limit",
};

/** An order type in words (#536): "moo" is "Market on open". */
export function orderTypeWords(orderType: string): string {
  const words = ORDER_TYPE_WORDS[orderType];
  if (words) return words;
  const plain = orderType.replace(/_/g, " ");
  return plain.charAt(0).toUpperCase() + plain.slice(1);
}

/** What an order was for (#566). */
export type OrderPurposeKind = "open" | "add" | "trim" | "close" | "protective_stop";
export type OrderPurpose = { kind: OrderPurposeKind; words: string };

const shares = (n: number) => `${n.toLocaleString("en-US")} share${Math.abs(n) === 1 ? "" : "s"}`;

/**
 * What an order was for, read from the run's record (#566): a protective stop from its tag, else
 * the intent's recorded target shares and order shares. The shares held before the order are the
 * target less the order, as the runtime sized it. Null when the intent or its target wasn't
 * recorded: the page says so rather than guessing.
 */
export function orderPurpose(order: Pick<OrderRecord, "tag" | "quantity">, intent: OrderIntentRecord | null): OrderPurpose | null {
  if (/^v3:attach_stop:/.test(order.tag ?? "")) return { kind: "protective_stop", words: "Protective stop" };
  const target = num(intent?.reason?.target_quantity);
  const qty = num(intent?.quantity);
  if (target == null || qty == null || qty === 0) return null;
  const held = target - qty;
  // No weight is shown: a share target (a Risk partial exit, a Portfolio share count) records the
  // weight held before it, not the weight it aims at.
  if (target === 0) return { kind: "close", words: `Close: sell all ${shares(held)}` };
  if (held === 0) return { kind: "open", words: `Open: buy ${shares(qty)}` };
  if (qty > 0) return { kind: "add", words: `Add ${shares(qty)}: ${held.toLocaleString("en-US")} → ${shares(target)}` };
  return { kind: "trim", words: `Trim ${shares(-qty)}: ${held.toLocaleString("en-US")} → ${shares(target)}` };
}

export type PurposeCounts = Record<OrderPurposeKind | "not_recorded", number>;

/** How many of the loaded sessions' orders were for each purpose (#566). */
export function purposeCounts(rows: SlotRow[]): PurposeCounts {
  const counts: PurposeCounts = { open: 0, add: 0, trim: 0, close: 0, protective_stop: 0, not_recorded: 0 };
  for (const row of rows) {
    for (const order of ordersOf(row)) {
      const purpose = orderPurpose(order, intentFor(row, order));
      counts[purpose ? purpose.kind : "not_recorded"] += 1;
    }
  }
  return counts;
}

/** The intent behind an order: the same symbol and tag in the session's intents. */
export function intentFor(row: SlotRow, order: OrderRecord): OrderIntentRecord | null {
  return intentsOf(row).find((i) => i.symbol === order.symbol && (i.tag ?? "") === (order.tag ?? "")) ?? null;
}

export type ExecutionTotals = { orders: number; filled: number; rejected: number; canceled: number; fees: number };

export function executionTotals(summaries: ExecutionSessionSummary[]): ExecutionTotals {
  return summaries.reduce(
    (t, s) => ({
      orders: t.orders + s.orders,
      filled: t.filled + s.filled,
      rejected: t.rejected + s.rejected,
      canceled: t.canceled + s.canceled,
      fees: t.fees + s.fees,
    }),
    { orders: 0, filled: 0, rejected: 0, canceled: 0, fees: 0 },
  );
}
