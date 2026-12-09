import type { V3Action, V3Document, V3Expr } from "./v3Document";

/** A literal or parameter's value as text, for Learn mode's "In this strategy". */
export function exprValue(expr: unknown, doc: V3Document, description?: string): string | undefined {
  if (!expr || typeof expr !== "object") return undefined;
  const e = expr as V3Expr;
  // A formula reads as the Spec's description of it (#688 review), not as "…".
  if (e.type !== "lit" && e.type !== "ref" && description) return description;
  if (e.type === "lit") return String(e.value);
  if (e.type === "ref" && e.ns === "param") {
    const param = doc.params[String(e.field)];
    return `param.${String(e.field)}${param ? ` = ${String(param.value)}` : ""}`;
  }
  if (e.type === "ref") return `${String(e.ns)}.${String(e.field)}`;
  return undefined;
}

/** An action's set values as text, e.g. `exit_fraction fraction 1`. */
export function actionValue(action: V3Action, doc: V3Document, describe?: (field: string) => string | undefined): string {
  const parts = Object.entries(action)
    .filter(([key]) => key !== "type")
    .map(([key, value]) => `${key} ${typeof value === "object" ? exprValue(value, doc, describe?.(key)) ?? "…" : String(value)}`);
  return [action.type, ...parts].join(" · ");
}
