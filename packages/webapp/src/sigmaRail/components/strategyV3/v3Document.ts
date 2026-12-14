/**
 * Strategy document version 3 types and pure helpers for Studio's editors (ADR 0009, 0025).
 *
 * The editors render from `V3Authoring`, which SigmaRail Spec derives from its own models
 * (`sigmarail_spec.authoring_v3`), so nothing here defines strategy semantics.
 */

import type { DecisionTimeline } from "../../lib/decisionTimeline";

export type V3Expr = { type: string; [key: string]: unknown };

export type V3Action = { type: string; [key: string]: unknown };

export type V3Rule = {
  id: string;
  label: string;
  when: V3Expr | null;
  then: V3Action[];
  priority?: number;
  once?: string | null;
};

export type V3OrderKey = { expr: V3Expr | null; direction: "asc" | "desc" };

export type V3Query = {
  type: "query";
  version: 3;
  from: string;
  fields: Record<string, V3Expr>;
  where?: V3Expr | null;
  order_by: V3OrderKey[];
  limit: V3Expr | null;
  [key: string]: unknown;
};

export type V3Allocation = {
  order_by: V3OrderKey[];
  max_positions: V3Expr | null;
  max_weight: V3Expr | null;
  max_exposure: V3Expr | null;
  cash_buffer: V3Expr | null;
  overflow: "skip" | "scale" | null;
  /** ADR 0045: optional; absent means no group limits. */
  groups?: V3GroupLimit[];
};

export type V3GroupLimit = {
  by: string;
  max_positions: V3Expr | null;
  max_weight: V3Expr | null;
  overflow: "skip" | "clip" | null;
};

export type V3Param = { type: "number" | "bool" | "string"; value: number | boolean | string; min?: number; max?: number };

/** ADR 0033: a confirmed market regime state that rules read as `regime.score` and `regime.on`. */
export type V3Regime = {
  weights: Record<string, number>;
  threshold: number;
  confirm_on: number;
  confirm_off: number;
  missing: "block" | "allow";
};

export type V3Document = {
  kind: "sigmarail.strategy";
  version: 3;
  name: string;
  params: Record<string, V3Param>;
  defs: Record<string, V3Expr>;
  /** When the strategy trades (ADR 0096): `minutes` only, and always, under before_open. */
  schedule: { decide: V3Decide; minutes?: number };
  /** ADR 0033: optional; absent means the document declares no regime. */
  regime?: V3Regime;
  /** `null` until set: a blank document from SigmaRail MCP saves without a query (ADR 0027). */
  universe: { query: V3Query | null; rules: V3Rule[] };
  alpha: { rules: V3Rule[] };
  portfolio: { rules: V3Rule[]; allocation: V3Allocation };
  risk: { mode: "none" } | { rules: V3Rule[] };
  execution: { rules: V3Rule[] };
};

export type V3SlotKey = "universe" | "alpha" | "portfolio" | "risk" | "execution";

export const V3_SLOTS: V3SlotKey[] = ["universe", "alpha", "portfolio", "risk", "execution"];

export type V3FieldKind =
  | "expr"
  | "expr_list"
  | "literal_list"
  | "order_keys"
  | "group_limits"
  | "enum"
  | "string"
  | "integer"
  | "number"
  | "literal";

/** When it trades (ADR 0096): the served values, today before_open and at_close; not a fixed pair. */
export type V3Decide = "before_open" | "at_close" | (string & {});

/** One order the runtime places: a type in a session (ADR 0028, ADR 0096 rule 2). */
export type V3OrderPair = { order_type: string; session: string };

/** A served enum value's own title and meaning (ADR 0096: the decide values). */
export type V3ValueText = { value: string; title?: string; meaning?: string };

export type V3FieldMeta = {
  name: string;
  required: boolean;
  kind: V3FieldKind;
  values?: (string | number | boolean)[];
  value_text?: V3ValueText[];
  default?: unknown;
  min_items?: number;
  item_fields?: V3FieldMeta[];
  /** Action-field text (ADR 0082); absent from older servers. */
  title?: string;
  unit?: string;
  meaning?: string;
  /** The one-line meaning for the field's row (#864); `meaning` stays for hover and Learn. */
  summary?: string;
  /** The words beside the value, e.g. "stocks" or "share of equity: 0.25 = 25%" (#864). */
  unit_text?: string;
  /** How to read the stored number: percent_of_equity shows 0.25 as "= 25% of equity" (#864). */
  display?: string;
  ge?: number;
  le?: number;
};

/** One thing the runtime does in a slot by itself; `records` are accepted record ids, e.g. `0013`. */
export type V3FixedBehaviour = { id: string; text: string; records: string[] };

/** One topic of a slot's served profile (ADR 0090, #810): capabilities and outputs. */
export type V3SlotProfileTopic = {
  id: string;
  title: string;
  summary?: string | null;
  text: string;
  /** Example rule ids the text names. */
  rules?: string[];
  records: string[];
  /** The run whose numbers the text cites, if any. */
  run?: string | null;
};

/** A slot's Learn profile (ADR 0090, #810): does → inputs → capabilities → outputs, and how its rules run. */
export type V3SlotProfile = {
  does: string;
  inputs: { id: string; text: string; namespaces: string[] }[];
  capabilities: V3SlotProfileTopic[];
  outputs: V3SlotProfileTopic[];
  rules_run: string;
  /** Said beside every topic that cites a run. */
  run_note?: string | null;
  /** The shared "How rules run" body, shown after this slot's own line. */
  rules_run_shared?: string | null;
  /** The headings of the profile's own topics, served so Studio writes none (principle 8). */
  titles: { does: string; inputs: string; rules_run: string };
};

export type V3Authoring = {
  authoring_version: number;
  /** Each decide value's decision timeline (ADR 0101 rule 6); absent from older servers. */
  decision_timeline?: Record<string, DecisionTimeline>;
  document: { kind: string; version: number };
  slots: {
    slot: V3SlotKey;
    decision_unit: string;
    namespaces: string[];
    actions: string[];
    no_match: string;
    /** The question the slot answers (ADR 0054 rule 1); absent from older servers. */
    question?: string;
    /** What the runtime does in the slot on its own, each with its records (ADR 0081). */
    fixed?: V3FixedBehaviour[];
    /** The slot's Learn profile (ADR 0090, #810); absent from older servers. */
    profile?: V3SlotProfile | null;
  }[];
  actions: {
    type: string;
    fields: V3FieldMeta[];
    terminal: boolean;
    doc: string | null;
    /** ADR 0082 text; absent from older servers. */
    title?: string;
    meaning?: string;
  }[];
  /**
   * `label` is the Spec's word ("is at least"); `title`, `meaning`, `example` and `group` are ADR 0088
   * rule 3 text (#728), absent from older servers.
   */
  nodes: {
    type: string;
    returns: "bool" | "number" | "any";
    fields: V3FieldMeta[];
    label?: string;
    title?: string;
    meaning?: string;
    example?: string;
    /** The id of the node's group in `node_groups`, e.g. `compare`. */
    group?: string;
  }[];
  /** The groups nodes are taught in, in order (ADR 0088 amendment, #1214); absent from older servers. */
  node_groups?: { id: string; title: string; meaning: string }[];
  fields: {
    ns: string;
    name: string;
    type: string;
    basis: string;
    description?: string;
    /** ADR 0082 text; absent from older servers. */
    title?: string;
    unit?: string;
    meaning?: string;
    /** False for a field the data doesn't compute yet (always unknown); absent means built (#889 review). */
    built?: boolean;
  }[];
  /** ADR 0082 namespace text; absent from older servers. */
  namespaces?: { ns: string; title?: string; meaning?: string }[];
  allocation: { fields: V3FieldMeta[] };
  /** `orders`: the (order_type, session) pairs the runtime places under each decide value (#839). */
  schedule: { fields: V3FieldMeta[]; orders?: Record<string, V3OrderPair[]> };
  /** `title` and `summary` caption the Parameters section (#864). */
  param: { fields: V3FieldMeta[]; title?: string; summary?: string };
  /** Rule options such as `priority` and `once`; absent from older servers. */
  rule?: { fields: V3FieldMeta[] };
  /** Run settings taught in Learn, such as costs (#855); absent from older servers. */
  run?: { fields: V3FieldMeta[] };
  risk_modes: string[];
  /** Diagnostics shown and counted as one under a title (#863); absent from older servers. */
  problem_groups?: V3ProblemGroup[];
};

/** Paths name rules by id (`alpha.rules[id=a1].when`); `rule_id` is set inside a rule. */
export type V3Diagnostic = { code: string; path: string; message: string; rule_id?: string | null };

/** Rule descriptions keyed by item key, `<slot>.rule.<id>` (Spec `describe_rules`). */
export type V3RuleDescriptions = Record<string, string>;

/** A new document: every slot is present and empty, so validation lists what is missing. */
export function blankV3Document(name: string): V3Document {
  return {
    kind: "sigmarail.strategy",
    version: 3,
    name,
    params: {},
    defs: {},
    // A new strategy trades at the close (ADR 0096), as the Spec's blank document does.
    schedule: { decide: "at_close" },
    universe: {
      query: {
        type: "query",
        version: 3,
        from: "screener",
        fields: { ticker: { type: "ref", ns: "row", field: "ticker" } },
        where: null,
        order_by: [{ expr: { type: "ref", ns: "row", field: "ticker" }, direction: "asc" }],
        limit: null,
      },
      rules: [],
    },
    alpha: { rules: [] },
    portfolio: {
      rules: [],
      allocation: {
        order_by: [],
        max_positions: null,
        max_weight: null,
        max_exposure: null,
        cash_buffer: null,
        overflow: null,
      },
    },
    risk: { mode: "none" },
    execution: { rules: [] },
  };
}

export function isV3Document(value: unknown): value is V3Document {
  return Boolean(
    value &&
      typeof value === "object" &&
      (value as { kind?: unknown }).kind === "sigmarail.strategy" &&
      (value as { version?: unknown }).version === 3,
  );
}

export function slotRules(doc: V3Document, slot: V3SlotKey): V3Rule[] | null {
  if (slot === "risk") return "rules" in doc.risk ? doc.risk.rules : null;
  return doc[slot].rules;
}

export function withSlotRules(doc: V3Document, slot: V3SlotKey, rules: V3Rule[]): V3Document {
  if (slot === "risk") return { ...doc, risk: { rules } };
  return { ...doc, [slot]: { ...doc[slot], rules } } as V3Document;
}

/** The next unused rule id for a slot: u1, a1, p1, r1, e1… */
export function nextRuleId(rules: V3Rule[], slot: V3SlotKey): string {
  const prefix = slot[0];
  const used = new Set(rules.map((r) => r.id));
  let n = rules.length + 1;
  while (used.has(`${prefix}${n}`)) n += 1;
  return `${prefix}${n}`;
}

/** A blank instance of an action: enums take their default or first value, expressions stay empty. */
export function blankAction(meta: V3Authoring["actions"][number]): V3Action {
  const action: V3Action = { type: meta.type };
  for (const field of meta.fields) {
    if (!field.required) continue;
    if (field.kind === "enum") action[field.name] = field.default ?? field.values?.[0] ?? null;
    else action[field.name] = null;
  }
  return action;
}

export function moveItem<T>(items: T[], index: number, delta: -1 | 1): T[] {
  const target = index + delta;
  if (target < 0 || target >= items.length) return items;
  const next = items.slice();
  [next[index], next[target]] = [next[target]!, next[index]!];
  return next;
}

/** Diagnostics whose path is `prefix` or inside it (`alpha.rules`, `alpha.rules[0].when`…). */
export function diagnosticsUnder(diagnostics: V3Diagnostic[], prefix: string): V3Diagnostic[] {
  return diagnostics.filter(
    (d) => d.path === prefix || d.path.startsWith(`${prefix}.`) || d.path.startsWith(`${prefix}[`),
  );
}

/** Diagnostics inside one rule, matched by the rule's id rather than its position. */
export function diagnosticsForRule(diagnostics: V3Diagnostic[], slot: V3SlotKey, ruleId: string): V3Diagnostic[] {
  return diagnosticsUnder(diagnostics, `${slot}.rules[id=${ruleId}]`);
}

/** The editable form of a stored document: the query gets an explicit empty `where`. */
export function documentForEditing(doc: V3Document): V3Document {
  const query = doc.universe.query;
  if (!query) return doc;
  return { ...doc, universe: { ...doc.universe, query: { where: null, ...query } } };
}

/**
 * Replace empty placeholders the editor uses (`null` expressions, blank `where`) so the
 * document sent to validation and save is exactly what the author wrote.
 */
export function documentForSave(doc: V3Document): V3Document {
  if (!doc.universe.query) return doc;
  const query = { ...doc.universe.query };
  if (query.where == null) delete query.where;
  return { ...doc, universe: { ...doc.universe, query } };
}

/** Check's diagnostics that count as one thing to do under one served title (#863). */
export type V3ProblemGroup = { path: string; code: string; title: string; meaning?: string };

/** Whether a diagnostic belongs to a served problem group: its code, at or under its path. */
export function inProblemGroup(d: V3Diagnostic, group: V3ProblemGroup): boolean {
  return d.code === group.code && (d.path === group.path || d.path.startsWith(`${group.path}.`));
}

/**
 * How many things a strategy has to do before it runs (#863): each served group with any member
 * counts once, so a blank strategy's five missing limits read as one.
 */
export function problemCount(diagnostics: V3Diagnostic[], groups: V3ProblemGroup[] = []): number {
  const hit = new Set<number>();
  let loose = 0;
  for (const d of diagnostics) {
    const g = groups.findIndex((group) => inProblemGroup(d, group));
    if (g >= 0) hit.add(g);
    else loose++;
  }
  return loose + hit.size;
}
