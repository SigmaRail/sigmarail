/**
 * A Screens screen as a version 3 Universe query (issue #429).
 *
 * A saved screen and a strategy's Universe query are the same mask over the screener (ADR 0051
 * rule 1): its `where`, `order_by` and limit. Screens still speaks `universe_query_v1`, whose
 * nodes map one to one onto version 3 nodes over the same table:
 *
 * - `col` is a `row` ref, `lit` is a `lit`;
 * - `gt`/`gte`/`lt`/`lte`/`eq`, `not`, `all`/`any` keep their names and shape;
 * - a `formula` chain `a op b op c` is the left-nested `add`/`sub`/`mul`/`div`;
 * - `limit_per_day` is the query's `limit`.
 *
 * Anything that has no version 3 node is reported, never dropped: a partial mask is a different
 * screen. Unknown fields are reported too, when the editor's field catalog is given.
 */
import type { V3Expr, V3OrderKey, V3Query } from "../components/strategyV3/v3Document";
import type { UniverseQueryV1 } from "../types";
import { normalizeAst, normalizeOperand, type AstComparison, type AstNode, type AstOperand } from "./screenAst";

const SCREENER_SOURCES = new Set(["screener", "daily_screener"]);
const ARITH: Record<string, string> = { "+": "add", "-": "sub", "*": "mul", "/": "div" };

export type ScreenConversion = { ok: true; query: V3Query } | { ok: false; reason: string };

class Unconvertible extends Error {}

function rowRef(field: string): V3Expr {
  return { type: "ref", ns: "row", field };
}

function convertOperand(op: AstOperand, used: Set<string>): V3Expr {
  if (op.type === "col") {
    used.add(op.name);
    return rowRef(op.name);
  }
  if (op.type === "lit") return { type: "lit", value: op.value };
  const node = ARITH[op.op];
  if (!node) throw new Unconvertible(`the operator “${op.op}” has no version 3 form`);
  const [first, ...rest] = op.args.map((arg) => convertOperand(arg, used));
  return rest.reduce<V3Expr>((left, right) => ({ type: node, left, right }), first!);
}

function convertNode(node: AstNode, used: Set<string>): V3Expr | null {
  if (node.type === "all" || node.type === "any") {
    const items = node.items.map((item) => convertNode(item, used));
    // An empty `all` is always true, as Screens reads it; an empty `any` is refused by Screens.
    if (node.type === "any" && (items.length === 0 || items.some((x) => x === null))) {
      throw new Unconvertible("it has an empty “any” group, which Screens can't run either");
    }
    const kept = items.filter((x): x is V3Expr => x !== null);
    if (kept.length === 0) return null;
    return { type: node.type, items: kept };
  }
  if (node.type === "not") {
    const item = convertNode(node.item, used);
    if (!item) throw new Unconvertible("a “not” has nothing inside it");
    return { type: "not", item };
  }
  const cmp = node as AstComparison;
  return { type: cmp.type, left: convertOperand(cmp.left, used), right: convertOperand(cmp.right, used) };
}

function convertOrder(item: unknown, used: Set<string>): V3OrderKey {
  const raw = (item ?? {}) as { field?: unknown; expr?: unknown; direction?: unknown };
  const direction = String(raw.direction ?? "desc").toLowerCase() === "asc" ? "asc" : "desc";
  if (typeof raw.field === "string" && raw.field) {
    used.add(raw.field);
    return { expr: rowRef(raw.field), direction };
  }
  const operand = normalizeOperand(raw.expr);
  if (!operand) throw new Unconvertible("one of its sort keys has no version 3 form");
  return { expr: convertOperand(operand, used), direction };
}

/** True when a `where` holds no conditions at all: none, or `all` groups with nothing inside. */
function isEmptyWhere(where: unknown): boolean {
  if (where == null) return true;
  if (typeof where !== "object") return false;
  const node = where as { type?: unknown; items?: unknown };
  return node.type === "all" && Array.isArray(node.items) && node.items.every(isEmptyWhere);
}

/** Parts of `universe_query_v1` that change membership and have no place in a version 3 query. */
const UNSUPPORTED_KEYS: Record<string, string> = {
  post_where: "a filter applied after ranking (post_where)",
  computed: "computed columns",
  joins: "joined tables",
  spine: "a custom row spine",
};

function isPresent(value: unknown): boolean {
  if (value == null) return false;
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === "object") return Object.keys(value as object).length > 0;
  return true;
}

/**
 * Convert a screen. `knownFields` is the set of `row` field names the editor offers; when given,
 * a screen that reads any other field is reported rather than opened with broken references.
 */
export function screenToV3Query(spec: UniverseQueryV1 | null | undefined, knownFields?: Set<string>): ScreenConversion {
  if (!spec || typeof spec !== "object") return { ok: false, reason: "the screen has no query" };
  if (spec.from && !SCREENER_SOURCES.has(String(spec.from))) {
    return { ok: false, reason: `it reads “${String(spec.from)}”; version 3 queries read the screener` };
  }
  const unsupported = Object.keys(UNSUPPORTED_KEYS).filter((key) => isPresent((spec as Record<string, unknown>)[key]));
  if (unsupported.length) {
    return { ok: false, reason: `it uses ${unsupported.map((key) => UNSUPPORTED_KEYS[key]).join(" and ")}` };
  }
  const used = new Set<string>();
  try {
    let where: V3Expr | null = null;
    if (!isEmptyWhere(spec.where)) {
      const ast = normalizeAst(spec.where);
      if (!ast) throw new Unconvertible("one of its filters has no version 3 form");
      where = convertNode(ast, used);
    }
    const order_by = (spec.order_by ?? []).map((item) => convertOrder(item, used));
    if (!order_by.some((key) => key.expr && (key.expr as { field?: unknown }).field === "ticker")) {
      // Screens breaks ties by ticker (`universe.py` appends `ticker asc`); say so explicitly.
      order_by.push({ expr: rowRef("ticker"), direction: "asc" });
    }
    const limitValue = spec.limit_per_day;
    let limit: V3Expr | null = null;
    if (limitValue != null) {
      if (typeof limitValue !== "number" || !Number.isInteger(limitValue) || limitValue < 1) {
        throw new Unconvertible(`its limit “${String(limitValue)}” is not a whole number of stocks`);
      }
      limit = { type: "lit", value: limitValue };
    }

    const fields: Record<string, V3Expr> = { ticker: rowRef("ticker") };
    for (const name of Array.isArray(spec.select) ? spec.select : []) {
      if (typeof name !== "string" || !name || name === "ticker") continue;
      if (knownFields && !knownFields.has(name)) continue; // shown columns don't decide membership
      fields[name] = rowRef(name);
    }

    if (knownFields) {
      const unknown = [...used].filter((name) => !knownFields.has(name)).sort();
      if (unknown.length) {
        throw new Unconvertible(
          `version 3 has no field${unknown.length === 1 ? "" : "s"} named ${unknown.map((n) => `“${n}”`).join(", ")}`,
        );
      }
    }
    return { ok: true, query: { type: "query", version: 3, from: "screener", fields, where, order_by, limit } };
  } catch (err) {
    if (err instanceof Unconvertible) return { ok: false, reason: err.message };
    throw err;
  }
}
