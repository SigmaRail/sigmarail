/** Rule/Action AST for SigmaRail's five fixed strategy slots. */

import strategyCapabilities from "../../../../sigmarail-spec/src/sigmarail_spec/data/strategy/capabilities.json";

export type ActionTypeId =
  | "exit"
  | "trim"
  | "ratchet_stop"
  | "cap_weight"
  | "arm_cooldown"
  | "set_flag"
  | "include_candidate"
  | "emit_insight"
  | "market_order"
  | "set_target"
  // C-FW-RULES Phase 2 — PCM allocation actions (PortfolioConstruction slot).
  | "enter"
  | "add"
  | "skip"
  | "resize"
  | "displace";

export type OperandAst =
  | { type: "col"; name: string }
  // Runtime position binding (C-SIGMARAIL-EXPR-V2) — resolves a field of the open
  // position context (entry/r/current_stop/…), not a screener row column.
  // Replaces the legacy `{"type":"col","name":"__position.<field>"}` spelling.
  | { type: "pos"; field: string }
  // Namespaced runtime binding — the general form (cand/hold/acct/pyr/regime
  // inside PCM rules + size_expr; ns="pos" is the same binding as `pos`).
  | { type: "ref"; ns: string; field: string }
  | { type: "lit"; value: number | string | boolean }
  | { type: "formula"; op: "+" | "-" | "*" | "/"; args: OperandAst[] }
  // C-SIGMARAIL-EXPR-V2: aggregate + piecewise operands (min/max n-ary, abs unary,
  // clamp ternary, cond piecewise over a bool `when`).
  | { type: "min"; args: OperandAst[] }
  | { type: "max"; args: OperandAst[] }
  | { type: "abs"; arg: OperandAst }
  | { type: "clamp"; value: OperandAst; min: OperandAst; max: OperandAst }
  | {
      type: "cond";
      when: Record<string, unknown>;
      then: OperandAst;
      otherwise: OperandAst;
    };

export type RuleAction =
  | ({ type: "exit" } & Partial<{ fraction: OperandAst }>)
  | ({ type: "trim" } & Partial<{ fraction: OperandAst }>)
  | ({ type: "ratchet_stop" } & Partial<{ to: OperandAst; mode: "max" | "set" }>)
  | ({ type: "cap_weight" } & Partial<{ to: OperandAst }>)
  | ({ type: "arm_cooldown" } & Partial<{ days: OperandAst }>)
  | ({ type: "set_flag" } & Partial<{ flag: string }>)
  | ({ type: "include_candidate" })
  | ({ type: "emit_insight" } & Partial<{ direction: "up" | "down" | "flat"; period_days: OperandAst; weight: OperandAst }>)
  | ({ type: "market_order" } & Partial<{ session: "moo" | "moc" }>)
  | ({ type: "set_target" } & Partial<{ weight: OperandAst }>)
  // PCM actions (C-FW-RULES Phase 2) — PortfolioConstruction slot only.
  | ({ type: "enter" } & Partial<{ size_scale: OperandAst }>)
  | ({ type: "add" } & Partial<{ size_scale: OperandAst }>)
  | ({ type: "skip" })
  | ({ type: "resize" } & Partial<{ to: OperandAst }>)
  | ({ type: "displace" } & Partial<{
      min_incumbent_days: OperandAst;
      max_incumbent_r: OperandAst;
      immune_rs: OperandAst;
      max_per_day: OperandAst;
      cooldown_days: OperandAst;
      incumbent_score: OperandAst;
    }>);

export type RuleSpec = {
  name: string;
  /** Inert draft rules remain visible while the user composes the condition/effects. */
  enabled?: boolean;
  priority: number;
  once: boolean;
  when: Record<string, unknown>;
  then: RuleAction[];
  tag?: string | null;
  /** Human-readable intent — display-only, never affects evaluation. */
  description?: string | null;
};

export type ActionMeta = {
  id: ActionTypeId;
  label: string;
  terminal: boolean;
  fields: readonly string[];
  hint: string;
  parameters: readonly ActionParameterMeta[];
  example: RuleAction;
  backends: readonly string[];
  authoringContracts: readonly string[];
};

export type ActionParameterMeta = {
  name: string;
  kind: "operand" | "literal";
  required: boolean;
  label: string;
  description: string;
  schema: Record<string, unknown>;
};

const actionMetadata = strategyCapabilities.actions as Array<{
  id: string; slots: string[]; label: string; terminal: boolean;
  operand_args: string[]; literal_args: string[]; description: string;
  example: RuleAction;
  parameters: ActionParameterMeta[];
  backends: string[];
  authoring_contracts: string[];
}>;

const canonicalSlotKeys = {
  universe: "UniverseSelection",
  alpha: "Alpha",
  portfolio: "PortfolioConstruction",
  risk: "RiskManagement",
  execution: "Execution",
} as const;

export function canonicalSlotPresentation(slot: keyof typeof canonicalSlotKeys): { label: string; purpose: string } {
  const metadata = (strategyCapabilities.slots as Record<string, { label?: string; purpose?: string }>)[canonicalSlotKeys[slot]];
  if (!metadata?.label || !metadata.purpose) throw new Error(`Spec capability metadata is missing for ${slot}`);
  return { label: metadata.label, purpose: metadata.purpose };
}

/** Node IDs allowed by the generated implementation catalog for this slot and result type. */
export function expressionNodeTypesForSlot(
  slot: "universe" | "alpha" | "portfolio" | "risk" | "execution",
  resultType: "boolean" | "number",
): string[] {
  const canonical = slot === "portfolio" ? "pcm" : slot;
  const nodes = strategyCapabilities.expression_nodes as Array<{
    type: string;
    capabilities: { result_type: string; slots: string[]; sites: string[]; backends: string[]; authoring_contracts: string[] };
  }>;
  return nodes
    .filter((node) => node.capabilities.result_type === resultType
      && node.capabilities.slots.includes(canonical)
      && node.capabilities.sites.includes("slot")
      && node.capabilities.authoring_contracts.includes("slot_rules_v1")
      && node.capabilities.backends.includes("python"))
    .map((node) => node.type)
    .sort();
}

function actionMeta(action: (typeof actionMetadata)[number]): ActionMeta {
  return {
    id: action.id as ActionTypeId,
    label: action.label,
    terminal: action.terminal,
    fields: [...action.operand_args, ...action.literal_args],
    hint: action.description,
    parameters: action.parameters,
    example: action.example,
    backends: action.backends,
    authoringContracts: action.authoring_contracts,
  };
}

/** Derived from the canonical generated Spec action registry. */
export const ACTION_CATALOG: readonly ActionMeta[] = actionMetadata
  .filter((action) => action.slots.includes("risk"))
  .map(actionMeta);

export const ACTION_META: Record<string, ActionMeta> = Object.fromEntries(
  ACTION_CATALOG.map((a) => [a.id, a]),
);

/** PortfolioConstruction actions, derived from the canonical Spec registry. */
export const PCM_ACTION_CATALOG: readonly ActionMeta[] = actionMetadata
  .filter((action) => action.slots.includes("pcm"))
  .map(actionMeta);

export const PCM_ACTION_META: Record<string, ActionMeta> = Object.fromEntries(
  PCM_ACTION_CATALOG.map((a) => [a.id, a]),
);

/** All actions (risk ∪ pcm) — for `isActionTypeId` lookups. */
const ALL_ACTION_META: Record<string, ActionMeta> = {
  ...Object.fromEntries(actionMetadata.map((action) => [action.id, actionMeta(action)])),
  ...PCM_ACTION_META,
  ...ACTION_META,
};

/** Slot-scoped action catalog, derived from the generated Spec capability document. */
export function catalogForSlot(slot: "universe" | "alpha" | "portfolio" | "pcm" | "risk" | "execution"): readonly ActionMeta[] {
  const canonical = slot === "pcm" ? "portfolio" : slot;
  const acceptedIds = canonical === "portfolio" ? ["portfolio", "pcm"] : [canonical];
  return actionMetadata.filter((action) => action.slots.some((actionSlot) => acceptedIds.includes(actionSlot))).map(actionMeta);
}

/** Actions explicitly declared for canonical five-slot rule authoring. */
export function catalogForCanonicalSlot(slot: "universe" | "alpha" | "portfolio" | "risk" | "execution"): readonly ActionMeta[] {
  return catalogForSlot(slot).filter((action) => action.authoringContracts.includes("slot_rules_v1"));
}

export function metaForAction(type: string, slot: "universe" | "alpha" | "portfolio" | "pcm" | "risk" | "execution"): ActionMeta | undefined {
  return catalogForSlot(slot).find((action) => action.id === type);
}

export function isActionTypeId(v: unknown): v is ActionTypeId {
  return typeof v === "string" && v in ALL_ACTION_META;
}

/** Format one action for a compact summary chip, e.g. `trim × 33%`. */
export function formatAction(action: RuleAction): string {
  const fractionText = (value: OperandAst | undefined, fallback: number) => {
    const operand = value ?? { type: "lit", value: fallback } as OperandAst;
    if (operand.type === "lit" && typeof operand.value === "number") {
      return `${Math.round(operand.value * 100)}%`;
    }
    return formulaText(operand);
  };
  switch (action.type) {
    case "include_candidate":
      return "include candidate";
    case "emit_insight":
      return `emit ${action.direction ?? "?"} insight (${formulaText(action.period_days)}d)`;
    case "market_order":
      return `market order at ${(action.session ?? "?").toUpperCase()}`;
    case "set_target":
      return `target weight ${action.weight ? formulaText(action.weight) : "?"}`;
    case "exit":
      return `exit ${fractionText(action.fraction, 1)}`;
    case "trim":
      return `trim × ${fractionText(action.fraction, 0)}`;
    case "ratchet_stop":
      return `stop → ${formulaText(action.to)} (${action.mode ?? "max"})`;
    case "cap_weight":
      return `cap ≤ ${formulaText(action.to)}`;
    case "arm_cooldown":
      return `cooldown ${formulaText(action.days)}`;
    case "enter":
      return `enter × ${formulaText(action.size_scale)}`;
    case "add":
      return `add × ${formulaText(action.size_scale)}`;
    case "skip":
      return "skip";
    case "resize":
      return `→ ${formulaText(action.to)}`;
    case "displace":
      return `displace weakest (≥${action.min_incumbent_days ?? 0}d, <${action.max_incumbent_r ?? 0}R)`;
    default:
      return (action as { type?: string }).type ?? "?";
  }
}

/** Compact infix rendering of an operand AST for display. */
export function formulaText(op: OperandAst | undefined | null): string {
  if (!op) return "?";
  switch (op.type) {
    case "col":
      return op.name;
    case "pos":
      return `pos.${op.field}`;
    case "ref":
      return `${op.ns}.${op.field}`;
    case "lit":
      return String(op.value);
    case "formula": {
      const joiner = ` ${op.op} `;
      const parts = op.args.map((a) =>
        // Parenthesize nested formulas/functions so `a * 1 - min(...)` can't
        // misread as `(a * 1) - min(...)` — display only, not parsed back.
        a && (a.type === "formula" || a.type === "cond")
          ? `(${formulaText(a)})`
          : formulaText(a),
      );
      return parts.length ? parts.join(joiner) : "?";
    }
    case "min":
      return `min(${op.args.map(formulaText).join(", ")})`;
    case "max":
      return `max(${op.args.map(formulaText).join(", ")})`;
    case "abs":
      return `abs(${formulaText(op.arg)})`;
    case "clamp":
      return `clamp(${formulaText(op.value)}, ${formulaText(op.min)}, ${formulaText(op.max)})`;
    case "cond":
      return `${formulaText(op.then)} if ${boolText(op.when)} else ${formulaText(op.otherwise)}`;
    default:
      return "?";
  }
}

const _CMP_TEXT: Record<string, string> = {
  gt: ">",
  gte: "≥",
  lt: "<",
  lte: "≤",
  eq: "=",
  neq: "≠",
};

/** Compact rendering of a BoolExprItem for `cond` summaries (display only). */
export function boolText(node: Record<string, unknown> | undefined | null): string {
  if (!node || typeof node !== "object") return "?";
  const t = node.type as string;
  if (t === "all" || t === "any") {
    const items = (node.items as Record<string, unknown>[] | undefined) ?? [];
    const joiner = t === "all" ? " ∧ " : " ∨ ";
    const inner = items.map(boolText).join(joiner);
    return items.length > 1 ? `(${inner})` : inner || "?";
  }
  if (t === "not") {
    return `¬${boolText(node.item as Record<string, unknown>)}`;
  }
  if (t === "in_tickers") {
    const tickers = Array.isArray(node.tickers) ? node.tickers.join(", ") : "";
    return `ticker in {${tickers || "?"}}`;
  }
  if (t in _CMP_TEXT) {
    const l = formulaText(node.left as OperandAst);
    const r = formulaText(node.right as OperandAst);
    return `${l} ${_CMP_TEXT[t]} ${r}`;
  }
  return t ?? "?";
}

const POSITION_FIELD_LABELS: Record<string, string> = {
  entry: "entry price",
  r: "open profit",
  highest_price: "highest price since entry",
  current_stop: "current protective stop",
  quantity: "position size",
  market_value: "position market value",
  days_held: "days held",
};

function naturalOperand(op: OperandAst | undefined | null): string {
  if (!op) return "the selected value";
  if (op.type === "pos") return POSITION_FIELD_LABELS[op.field] ?? op.field.replaceAll("_", " ");
  if (op.type === "ref") {
    const namespace = { acct: "account", cand: "candidate", hold: "holding", pyr: "pyramid", regime: "market regime" }[op.ns] ?? op.ns;
    return `${namespace} ${op.field.replaceAll("_", " ")}`;
  }
  if (op.type === "col") return op.name.replaceAll("_", " ");
  if (op.type === "lit") return String(op.value);
  if (op.type === "formula" && op.op === "*" && op.args.length === 2) {
    const [left, right] = op.args;
    const factor = right?.type === "lit" && typeof right.value === "number"
      ? right
      : left?.type === "lit" && typeof left.value === "number" ? left : null;
    const base = factor === right ? left : right;
    if (factor && base && typeof factor.value === "number" && factor.value > 0 && factor.value <= 1) {
      const percent = Math.round(factor.value * 100);
      return `${percent}% of ${naturalOperand(base)}`;
    }
  }
  if (op.type === "formula") {
    const parts = op.args.map(naturalOperand);
    const joiner = { "+": " plus ", "-": " minus ", "*": " times ", "/": " divided by " }[op.op];
    return parts.join(joiner);
  }
  if (op.type === "min" || op.type === "max") {
    return `${op.type === "min" ? "the lower of" : "the higher of"} ${op.args.map(naturalOperand).join(" and ")}`;
  }
  return formulaText(op);
}

function naturalCondition(node: Record<string, unknown> | undefined | null): string {
  if (!node || typeof node !== "object") return "the condition is met";
  const type = String(node.type ?? "");
  if (type === "all" || type === "any") {
    const items = (Array.isArray(node.items) ? node.items : []) as Record<string, unknown>[];
    return items.map(naturalCondition).join(type === "all" ? " and " : " or ") || "the condition is met";
  }
  if (type === "not") return `not (${naturalCondition(node.item as Record<string, unknown>)})`;
  const comparisons: Record<string, string> = {
    gt: "is above",
    gte: "is at least",
    lt: "is below",
    lte: "is at most",
    eq: "equals",
    neq: "does not equal",
  };
  if (!(type in comparisons)) return boolText(node);
  const left = node.left as OperandAst | undefined;
  const right = node.right as OperandAst | undefined;
  let leftText = naturalOperand(left);
  let rightText = naturalOperand(right);
  if (left?.type === "pos" && left.field === "r") {
    leftText = "open profit";
    if (right?.type === "lit" && typeof right.value === "number") rightText = `${right.value}R`;
  }
  return `${leftText} ${comparisons[type]} ${rightText}`;
}

function naturalAction(action: RuleAction): string {
  switch (action.type) {
    case "exit": {
      const fraction = action.fraction;
      const numeric = fraction?.type === "lit" && typeof fraction.value === "number" ? fraction.value : null;
      return numeric === 1
        ? "close the position"
        : `sell ${numeric == null ? formulaText(fraction) : `${Math.round(numeric * 100)}%`} of the position`;
    }
    case "trim": {
      const fraction = action.fraction;
      const numeric = fraction?.type === "lit" && typeof fraction.value === "number" ? fraction.value : null;
      return `sell ${numeric == null ? formulaText(fraction) : `${Math.round(numeric * 100)}%`} of the position`;
    }
    case "ratchet_stop":
      return `${action.mode === "set" ? "set" : "raise (never lower)"} the protective stop to ${naturalOperand(action.to)}`;
    case "cap_weight":
      return `cap the position at ${naturalOperand(action.to)} of the portfolio`;
    case "arm_cooldown":
      return `block re-entry for ${formulaText(action.days)} days`;
    case "set_flag":
      return `mark the position ${String(action.flag ?? "flagged").replaceAll("_", " ")}`;
    case "enter":
      return `enter at ${naturalOperand(action.size_scale)} of the calculated size`;
    case "add":
      return `add at ${naturalOperand(action.size_scale)} of the calculated size`;
    case "skip":
      return "skip this candidate";
    case "resize":
      return `set the position to ${naturalOperand(action.to)} of the portfolio`;
    case "displace":
      return `replace a qualifying holding after ${formulaText(action.min_incumbent_days)} days if its open profit is below ${formulaText(action.max_incumbent_r)}R`;
    default:
      return formatAction(action);
  }
}

/** Generated from the active rule AST; unlike the legacy description field, it cannot drift from the selected values. */
export function summarizeRule(rule: Pick<RuleSpec, "when" | "then">): string {
  const condition = naturalCondition(rule.when);
  const actions = rule.then.map(naturalAction);
  return `When ${condition}, ${actions.join(", then ") || "take no action"}.`;
}

/** Parse stored rules, preserving inert drafts so the editor can finish composing them. */
export function parseRules(raw: unknown): RuleSpec[] {
  if (!Array.isArray(raw)) return [];
  const out: RuleSpec[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const r = item as Record<string, unknown>;
    if (typeof r.name !== "string" || !r.name) continue;
    if (!r.when || typeof r.when !== "object") continue;
    const then = Array.isArray(r.then) ? (r.then as RuleAction[]) : [];
    out.push({
      name: r.name,
      enabled: typeof r.enabled === "boolean" ? r.enabled : undefined,
      priority: typeof r.priority === "number" ? r.priority : 0,
      once: r.once === true,
      when: normalizeBoolAst(r.when) as Record<string, unknown>,
      then: then.map((a) => {
        if (!a || typeof a !== "object") return a;
        const next = { ...a } as Record<string, unknown>;
        const parameters = isActionTypeId(next.type)
          ? ALL_ACTION_META[next.type]?.parameters ?? []
          : [];
        for (const parameter of parameters) {
          if (parameter.kind !== "operand" || !(parameter.name in next)) continue;
          const value = next[parameter.name];
          next[parameter.name] = typeof value === "number"
            ? { type: "lit", value }
            : normalizeOperandAst(value);
        }
        return next as RuleAction;
      }),
      tag: typeof r.tag === "string" ? r.tag : null,
      description: typeof r.description === "string" ? r.description : null,
    });
  }
  return out;
}

/**
 * Canonicalize the legacy `{"type":"col","name":"__position.<f>"}` spelling into
 * `{"type":"pos","field":<f>}` in place — both evaluate identically at runtime;
 * `pos` is the authored form. Stored specs migrate on their next save.
 */
/** PCM decision-unit namespaces (`ref` operands) — `col __<ns>.<f>` migrates the same way as `__position.`. */
const REF_NAMESPACES = ["cand", "hold", "acct", "pyr", "regime"] as const;

export function normalizeOperandAst(node: unknown): unknown {
  if (Array.isArray(node)) return node.map(normalizeOperandAst);
  if (!node || typeof node !== "object") return node;
  const o = node as Record<string, unknown>;
  if (
    o.type === "col" &&
    typeof o.name === "string" &&
    o.name.startsWith("__position.")
  ) {
    return { type: "pos", field: o.name.slice("__position.".length) };
  }
  if (o.type === "col" && typeof o.name === "string" && o.name.startsWith("__")) {
    const rest = o.name.slice(2);
    const dot = rest.indexOf(".");
    const ns = dot > 0 ? rest.slice(0, dot) : "";
    if ((REF_NAMESPACES as readonly string[]).includes(ns)) {
      return { type: "ref", ns, field: rest.slice(dot + 1) };
    }
  }
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(o)) out[k] = normalizeOperandAst(v);
  return out;
}

/** Same normalization for a BoolExpr root (delegates — `pos` lives in operands). */
export function normalizeBoolAst(node: unknown): unknown {
  return normalizeOperandAst(node);
}

export function rulesToJson(rules: RuleSpec[]): Record<string, unknown>[] {
  return rules.map((r) => ({
    name: r.name,
    ...(r.enabled !== undefined ? { enabled: r.enabled } : {}),
    priority: r.priority ?? 0,
    once: r.once === true,
    when: r.when,
    then: r.then,
    ...(r.tag ? { tag: r.tag } : {}),
    ...(r.description ? { description: r.description } : {}),
  }));
}

/** Stable id for React keys. */
export function ruleKey(rule: RuleSpec, index: number): string {
  return `${rule.name}#${index}`;
}

/**
 * Well-formed default operand for a pill-editor type switch (morph). Every
 * kind produces a valid node so a click never yields a broken AST.
 */
export function defaultOperand(type: string): OperandAst {
  switch (type) {
    case "col":
      return { type: "col", name: "close" };
    case "pos":
      return { type: "pos", field: "r" };
    case "ref":
      return { type: "ref", ns: "cand", field: "price" };
    case "lit":
      return { type: "lit", value: 1 };
    case "formula":
      return {
        type: "formula",
        op: "*",
        args: [
          { type: "lit", value: 1 },
          { type: "lit", value: 1 },
        ],
      };
    case "min":
      return { type: "min", args: [{ type: "lit", value: 0 }] };
    case "max":
      return { type: "max", args: [{ type: "lit", value: 0 }] };
    case "abs":
      return { type: "abs", arg: { type: "lit", value: 1 } };
    case "clamp":
      return {
        type: "clamp",
        value: { type: "lit", value: 0 },
        min: { type: "lit", value: 0 },
        max: { type: "lit", value: 1 },
      };
    case "cond":
      return {
        type: "cond",
        when: defaultBoolNode("gte"),
        then: { type: "lit", value: 1 },
        otherwise: { type: "lit", value: 0 },
      };
    default:
      return { type: "lit", value: 0 };
  }
}

/** Well-formed default BoolExpr node for pill-editor type morphs / "+ condition". */
export function defaultBoolNode(type: string): Record<string, unknown> {
  if (type === "bool") return { type: "bool", value: false };
  if (type === "all" || type === "any") return { type, items: [] };
  if (type === "not") return { type: "not", item: defaultBoolNode("gte") };
  return {
    type: type && type !== "cmp" ? type : "gte",
    left: { type: "pos", field: "r" },
    right: { type: "lit", value: 0 },
  };
}

/** New empty rule for "add rule". */
export function emptyRule(index: number, slot: "risk" | "pcm" = "risk"): RuleSpec {
  void slot;
  return {
    name: `rule_${index + 1}`,
    enabled: false,
    priority: 0,
    once: false,
    when: { type: "bool", value: false },
    then: [],
    tag: null,
    description: null,
  };
}
