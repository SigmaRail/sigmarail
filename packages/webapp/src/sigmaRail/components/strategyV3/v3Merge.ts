/**
 * Items and the three-way merge for version 3 documents (strategy-editing design, sections 2
 * and 6.4).
 *
 * Like the Spec, the optional top-level `regime` (ADR 0033) is one item, `regime`.
 *
 * This is the TypeScript twin of `sigmarail_spec.edits.items` and `merge_documents`. The jest
 * tests run it against the Spec package's fixtures (`tests/fixtures/editing/`), so the two
 * must give the same results. Nothing here defines strategy semantics.
 */

import { V3_SLOTS, type V3Document, type V3FieldMeta, type V3Regime, type V3Rule, type V3SlotKey } from "./v3Document";
import { modelFieldName, servedLabel } from "../../lib/servedTitle";

export const ALLOCATION_FIELDS = [
  "order_by",
  "max_positions",
  "max_weight",
  "max_exposure",
  "cash_buffer",
  "overflow",
] as const;

/** Allocation fields a document may omit (ADR 0045): an item exists only when the field does. */
export const OPTIONAL_ALLOCATION_FIELDS = ["groups"] as const;

export type V3Items = Record<string, unknown>;

/** Canonical JSON used to compare item values: sorted keys, compact, `undefined` dropped. */
export function canonical(value: unknown): string {
  if (value === null || typeof value !== "object") return JSON.stringify(value) ?? "null";
  if (Array.isArray(value)) return `[${value.map((v) => (v === undefined ? "null" : canonical(v))).join(",")}]`;
  const entries = Object.keys(value as Record<string, unknown>)
    .filter((k) => (value as Record<string, unknown>)[k] !== undefined)
    .sort()
    .map((k) => `${JSON.stringify(k)}:${canonical((value as Record<string, unknown>)[k])}`);
  return `{${entries.join(",")}}`;
}

function rulesOf(doc: V3Document, slot: V3SlotKey): V3Rule[] {
  if (slot === "risk") return "rules" in doc.risk ? doc.risk.rules : [];
  return doc[slot].rules;
}

const RULE_ORDER_KEYS: ReadonlySet<string> = new Set(V3_SLOTS.map((slot) => `${slot}.order`));

/**
 * Whether an item key is a slot's rule order. A param, def or rule may itself be named `order`
 * (`params.order`, `defs.order`, `<slot>.rule.order`); those are ordinary items.
 */
export function isRuleOrder(key: string): boolean {
  return RULE_ORDER_KEYS.has(key);
}

/** The document as items, the smallest parts that change independently. */
export function items(doc: V3Document): V3Items {
  const out: V3Items = { name: doc.name, schedule: doc.schedule, "universe.query": doc.universe.query };
  if (doc.regime != null) out.regime = doc.regime;
  for (const [name, spec] of Object.entries(doc.params)) out[`params.${name}`] = spec;
  for (const [name, expr] of Object.entries(doc.defs)) out[`defs.${name}`] = expr;
  const riskRules = "rules" in doc.risk;
  out["risk.mode"] = riskRules ? "rules" : "none";
  for (const slot of V3_SLOTS) {
    if (slot === "risk" && !riskRules) continue;
    const rules = rulesOf(doc, slot);
    for (const rule of rules) out[`${slot}.rule.${rule.id}`] = rule;
    out[`${slot}.order`] = rules.map((r) => r.id);
  }
  for (const field of ALLOCATION_FIELDS) out[`portfolio.allocation.${field}`] = doc.portfolio.allocation[field];
  for (const field of OPTIONAL_ALLOCATION_FIELDS) {
    if (doc.portfolio.allocation[field] !== undefined) out[`portfolio.allocation.${field}`] = doc.portfolio.allocation[field];
  }
  return out;
}

function ordered(values: V3Items, prefix: string, preferred: string[]): string[] {
  const names = Object.keys(values)
    .filter((k) => k.startsWith(prefix))
    .map((k) => k.slice(prefix.length));
  const first = [...new Set(preferred)].filter((n) => names.includes(n));
  return [...first, ...names.filter((n) => !first.includes(n))];
}

/** Rebuild a document from items, in canonical slot order. */
export function fromItems(values: V3Items, paramOrder: string[] = [], defOrder: string[] = []): V3Document {
  const allocation = Object.fromEntries(ALLOCATION_FIELDS.map((f) => [f, values[`portfolio.allocation.${f}`]]));
  for (const field of OPTIONAL_ALLOCATION_FIELDS) {
    if (`portfolio.allocation.${field}` in values) allocation[field] = values[`portfolio.allocation.${field}`];
  }
  const slotRules = (slot: V3SlotKey) =>
    ((values[`${slot}.order`] as string[] | undefined) ?? [])
      .filter((id) => `${slot}.rule.${id}` in values)
      .map((id) => values[`${slot}.rule.${id}`] as V3Rule);
  const doc = {
    kind: "sigmarail.strategy",
    version: 3,
    name: values.name as string,
    params: Object.fromEntries(ordered(values, "params.", paramOrder).map((n) => [n, values[`params.${n}`]])),
    defs: Object.fromEntries(ordered(values, "defs.", defOrder).map((n) => [n, values[`defs.${n}`]])),
    schedule: values.schedule,
    universe: { query: values["universe.query"], rules: slotRules("universe") },
    alpha: { rules: slotRules("alpha") },
    portfolio: { rules: slotRules("portfolio"), allocation },
    risk: values["risk.mode"] === "rules" ? { rules: slotRules("risk") } : { mode: "none" },
    execution: { rules: slotRules("execution") },
  } as V3Document;
  if (values.regime != null) doc.regime = values.regime as V3Regime;
  return doc;
}

/** Item keys whose value differs, or that exist on one side only. */
export function changedItems(before: V3Document, after: V3Document): Set<string> {
  const a = items(before);
  const b = items(after);
  const out = new Set<string>();
  for (const key of new Set([...Object.keys(a), ...Object.keys(b)])) {
    if (!(key in a) || !(key in b) || canonical(a[key]) !== canonical(b[key])) out.add(key);
  }
  return out;
}

export type V3MergeConflict = { key: string; base: unknown; mine: unknown; theirs: unknown };

export type V3MergeResult = {
  /** The merged document; a conflicting item keeps their value until it is resolved. */
  document: V3Document;
  conflicts: V3MergeConflict[];
};

const MISSING = Symbol("missing");
type Maybe = unknown | typeof MISSING;

function norm(value: Maybe): string | typeof MISSING {
  return value === MISSING ? MISSING : canonical(value);
}

function mergeOrder(base: string[], mine: string[], theirs: string[]): string[] {
  const same = (x: string[], y: string[]) => x.length === y.length && x.every((v, i) => v === y[i]);
  if (same(mine, base)) return [...theirs];
  if (same(theirs, base)) return [...mine];
  return [...theirs, ...mine.filter((r) => !theirs.includes(r) && !base.includes(r))];
}

function get(values: V3Items, key: string): Maybe {
  return key in values ? values[key] : MISSING;
}

/** Three-way merge by item. Rule order never conflicts. */
export function mergeDocuments(base: V3Document, mine: V3Document, theirs: V3Document): V3MergeResult {
  const b = items(base);
  const m = items(mine);
  const t = items(theirs);
  const merged: V3Items = {};
  const conflicts: V3MergeConflict[] = [];
  const keys = [...new Set([...Object.keys(b), ...Object.keys(m), ...Object.keys(t)])].sort();

  for (const key of keys) {
    if (isRuleOrder(key)) continue;
    const bv = get(b, key);
    const mv = get(m, key);
    const tv = get(t, key);
    let result: Maybe;
    if (norm(mv) === norm(bv)) result = tv;
    else if (norm(tv) === norm(bv) || norm(tv) === norm(mv)) result = mv;
    else {
      const plain = (v: Maybe) => (v === MISSING ? null : v);
      conflicts.push({ key, base: plain(bv), mine: plain(mv), theirs: plain(tv) });
      result = tv;
    }
    if (result !== MISSING) merged[key] = result;
  }

  for (const slot of V3_SLOTS) {
    const order = mergeOrder(
      (b[`${slot}.order`] as string[] | undefined) ?? [],
      (m[`${slot}.order`] as string[] | undefined) ?? [],
      (t[`${slot}.order`] as string[] | undefined) ?? [],
    );
    const prefix = `${slot}.rule.`;
    const present = Object.keys(merged)
      .filter((k) => k.startsWith(prefix))
      .map((k) => k.slice(prefix.length));
    const final = [...new Set(order)].filter((r) => present.includes(r));
    merged[`${slot}.order`] = [...final, ...present.filter((r) => !final.includes(r))];
  }

  const document = fromItems(
    merged,
    [...Object.keys(theirs.params), ...Object.keys(mine.params)],
    [...Object.keys(theirs.defs), ...Object.keys(mine.defs)],
  );
  return { document, conflicts };
}

export type V3Resolution = "mine" | "theirs";

/**
 * Apply the author's choice for each conflicting item to a merge result. An item that is
 * missing on the chosen side is removed; rule order is kept, and a kept rule that the merge
 * dropped is appended to its slot.
 */
export function resolveConflicts(
  result: V3MergeResult,
  mine: V3Document,
  resolutions: Record<string, V3Resolution>,
): V3Document {
  const values = items(result.document);
  const mineItems = items(mine);
  for (const conflict of result.conflicts) {
    const choice = resolutions[conflict.key];
    if (choice !== "mine") continue;
    if (conflict.key in mineItems) values[conflict.key] = mineItems[conflict.key];
    else delete values[conflict.key];
    const rule = /^(universe|alpha|portfolio|risk|execution)\.rule\.(.+)$/.exec(conflict.key);
    if (rule) {
      const orderKey = `${rule[1]}.order`;
      const current = (values[orderKey] as string[] | undefined) ?? [];
      const order = current.filter((id) => id !== rule[2]);
      if (conflict.key in values && current.includes(rule[2]!)) {
        order.splice(current.indexOf(rule[2]!), 0, rule[2]!);
      } else if (conflict.key in values) {
        const mineOrder = (mineItems[orderKey] as string[] | undefined) ?? [];
        const at = mineOrder.indexOf(rule[2]!);
        const before = mineOrder.slice(0, at).reverse().find((id) => order.includes(id));
        order.splice(before ? order.indexOf(before) + 1 : 0, 0, rule[2]!);
      }
      values[orderKey] = order;
    }
  }
  return fromItems(values, Object.keys(result.document.params), Object.keys(result.document.defs));
}

/**
 * Human-readable name for an item key, for the conflict panel and highlights. An allocation field
 * reads by its served title (#1004), given the served allocation fields.
 */
export function describeItemKey(key: string, allocationFields?: V3FieldMeta[]): string {
  const rule = /^(universe|alpha|portfolio|risk|execution)\.rule\.(.+)$/.exec(key);
  if (rule) return `${rule[1]![0]!.toUpperCase()}${rule[1]!.slice(1)} rule “${rule[2]}”`;
  if (key.startsWith("params.")) return `Parameter ${key.slice(7)}`;
  if (key.startsWith("defs.")) return `Definition ${key.slice(5)}`;
  if (key.startsWith("portfolio.allocation.")) {
    return `Allocation: ${servedLabel(modelFieldName(allocationFields, "allocation", key.slice(21)))}`;
  }
  if (key === "universe.query") return "Universe query";
  if (key === "risk.mode") return "Risk mode";
  return key[0]!.toUpperCase() + key.slice(1);
}

export type V3Reconciled = {
  /** The new local document (in saved form). */
  doc: V3Document;
  /** The new base: always theirs. */
  base: V3Document;
  /** Item keys the other author changed, highlighted until the next save. */
  changed: Set<string>;
  /** Conflicts still to resolve; saving is disabled until this is empty. */
  conflicts: V3MergeConflict[];
  /** What `doc` was before the merge, which **Keep mine** restores from. */
  mine: V3Document;
};

/**
 * What Studio does when another save arrives (design section 6.3). Without local edits it
 * takes theirs; with them it merges, so only the author's unsaved changes stay dirty.
 */
export function reconcileRemote(base: V3Document, doc: V3Document, theirs: V3Document): V3Reconciled {
  const changed = changedItems(base, theirs);
  if (changedItems(base, doc).size === 0) {
    return { doc: theirs, base: theirs, changed, conflicts: [], mine: doc };
  }
  const result = mergeDocuments(base, doc, theirs);
  return { doc: result.document, base: theirs, changed, conflicts: result.conflicts, mine: doc };
}
