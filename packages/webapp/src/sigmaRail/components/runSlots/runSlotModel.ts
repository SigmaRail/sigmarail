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

const OUTCOMES: Record<string, Outcome> = {
  added: "taken",
  kept: "held",
  increased: "taken",
  retargeted: "taken",
  scaled: "scaled",
  clipped: "scaled",
  capped_max_weight: "scaled",
  capped_room: "scaled",
  skipped: "skipped",
  exited: "exited",
};

/** Taken, held, scaled, skipped or exited, from the recorded decision status; null for a status this UI doesn't know. */
export function decisionOutcome(status: string): Outcome | null {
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
    const o = decisionOutcome(d.status);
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
