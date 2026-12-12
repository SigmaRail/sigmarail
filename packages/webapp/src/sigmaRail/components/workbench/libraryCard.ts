/**
 * Plain words for a Strategy library card (issue #471): what a strategy trades and when it was
 * last saved. Never a runtime class name, an internal id or a storage detail.
 */
import { plainCode } from "../../lib/servedTitle";
import { isV3Document, type V3Expr } from "../strategyV3/v3Document";
import type { BacktestSpecSummary } from "../../types";
import { formatDate, MISSING } from "../../lib/format";

/** A field the card names, as its exact name marked when it has no plain name (#1004). */
function words(field: string): string {
  return plainCode(field.trim());
}

function count(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** How many conditions an expression joins at its top level. */
function conditionCount(where: V3Expr | null | undefined): number {
  if (!where) return 0;
  const node = where as { type?: string; items?: unknown[] };
  if (node.type === "all" && Array.isArray(node.items)) return node.items.length;
  return 1;
}

function literalNumber(expr: unknown): number | null {
  if (typeof expr === "number") return expr;
  const node = expr as { type?: string; value?: unknown } | null;
  return node?.type === "lit" && typeof node.value === "number" ? node.value : null;
}

function rowField(expr: unknown): string | null {
  const node = expr as { type?: string; ns?: string; field?: unknown } | null;
  return node?.type === "ref" && node.ns === "row" && typeof node.field === "string" ? node.field : null;
}

/** The ticker a Universe is pinned to, when its condition is just `ticker == "X"`. */
function singleTicker(where: V3Expr | null | undefined): string | null {
  const node = where as { type?: string; left?: unknown; right?: unknown } | null;
  if (node?.type !== "eq") return null;
  const [ref, lit] = rowField(node.left) === "ticker" ? [node.left, node.right] : [node.right, node.left];
  if (rowField(ref) !== "ticker") return null;
  const value = (lit as { type?: string; value?: unknown } | null);
  return value?.type === "lit" && typeof value.value === "string" ? value.value : null;
}

function listTickers(symbols: string[]): string {
  const shown = symbols.slice(0, 3).join(", ");
  return symbols.length > 3 ? `${shown} and ${symbols.length - 3} more` : shown;
}

/** One sentence on what the strategy trades. */
export function describeTrades(spec: BacktestSpecSummary): string {
  if (spec.symbols?.length) return `Trades ${listTickers(spec.symbols)}.`;
  const doc = spec.spec;
  if (isV3Document(doc)) {
    const query = doc.universe?.query;
    if (!query) return "No Universe yet.";
    const only = singleTicker(query.where);
    if (only) return `Trades ${only}.`;
    const parts = [`Stocks from the ${words(String(query.from ?? "screener"))}`];
    const conditions = conditionCount(query.where);
    parts.push(conditions ? `that pass ${count(conditions, "condition", "conditions")}` : "with no conditions");
    const first = query.order_by?.[0];
    const field = first ? rowField(first.expr) : null;
    let sentence = parts.join(" ");
    if (field) sentence += `, ${first!.direction === "asc" ? "lowest" : "highest"} ${words(field)} first`;
    const limit = literalNumber(query.limit);
    if (limit != null) sentence += `, up to ${limit} a day`;
    return `${sentence}.`;
  }
  const screen = spec.screener_summary;
  if (screen?.has_screener) {
    const rules = screen.rules_count ? ` with ${count(screen.rules_count, "rule", "rules")}` : "";
    const limit = screen.limit_per_day ? `, top ${screen.limit_per_day} a day` : "";
    return `Stocks from a screen${rules}${limit}.`;
  }
  if (spec.catalog_template_id) return "Stocks from a preset screen.";
  return "What it trades isn't recorded.";
}

/** "Saved 7 Dec 2026", or null when the strategy carries no date. */
export function describeSaved(spec: BacktestSpecSummary): string | null {
  const iso = spec.last_saved?.at ?? spec.updated_at ?? spec.created_at;
  if (!iso) return null;
  const day = formatDate(iso);
  if (day === MISSING) return null;
  const by = spec.last_saved?.source === "mcp" ? " by a SigmaRail MCP agent" : "";
  return `Saved ${day}${by}`;
}

/** What kind of library item this is, or null for an ordinary strategy. */
export function kindLabel(spec: BacktestSpecSummary): string | null {
  if (spec.is_system || spec.catalog_template_id) return "Starter template";
  if (spec.is_template) return "Saved template";
  return null;
}
