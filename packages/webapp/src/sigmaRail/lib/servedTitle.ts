import type { V3Authoring, V3FieldMeta } from "../components/strategyV3/v3Document";

/**
 * One lookup for the name a person reads (#1004, ADR 0082, ADR 0088): the served title of a field,
 * action, expression node, namespace or model field, with the exact name kept for hover and Learn
 * (the name an MCP agent uses).
 *
 * With no served title it never swaps underscores for spaces, which hides the gap and reads like a
 * title. It gives the served comment text when there is one, and otherwise the exact name marked
 * as having no plain name yet (designer, #1004), so two untitled names still read apart.
 */
export type ServedName = {
  /** What the page shows. */
  text: string;
  /** The exact name, for hover and Learn. */
  exact: string;
  /** "title": served title; "comment": the source's own comment text; "none": no plain name yet. */
  source: "title" | "comment" | "none";
};

export type ServedKind = "field" | "action" | "node" | "namespace" | "model_field";

/** Shown beside an exact name that has no plain name yet. */
export const NO_PLAIN_NAME = "no plain name yet";

type Gap = { kind: ServedKind; name: string };
const gaps = new Map<string, Gap>();

function named(kind: ServedKind, exact: string, title: string | null | undefined, comment?: string | null): ServedName {
  if (title) return { text: title, exact, source: "title" };
  if (comment) return { text: comment, exact, source: "comment" };
  gaps.set(`${kind}:${exact}`, { kind, name: exact });
  return { text: exact, exact, source: "none" };
}

/**
 * A served name as plain text, for a place that can't style it (a select's option, an aria-label):
 * its title or comment, or the exact name followed by "(no plain name yet)".
 */
export function servedLabel(name: ServedName): string {
  return name.source === "none" ? `${name.exact} (${NO_PLAIN_NAME})` : name.text;
}

/**
 * A recorded code with no served words (a reason, a limit, an order type or status, a measure key):
 * a single plain word reads as it is ("slippage"); anything else reads as its exact name, marked
 * (#1004). It never swaps underscores for spaces.
 */
export function plainCode(code: string): string {
  return /^[a-z]+$/i.test(code) ? code : servedLabel(named("field", code, undefined));
}

/** The names looked up this session that had no served title or comment, for the #1004 gap list. */
export function missingTitles(): Gap[] {
  return [...gaps.values()].sort((a, b) => `${a.kind}:${a.name}`.localeCompare(`${b.kind}:${b.name}`));
}

/** For tests: forget the names collected so far. */
export function clearMissingTitles(): void {
  gaps.clear();
}

/** A data field in a namespace: "Relative strength rating" for row.rs_rating. */
export function fieldName(authoring: Pick<V3Authoring, "fields"> | null | undefined, ns: string, name: string): ServedName {
  const field = authoring?.fields.find((f) => f.ns === ns && f.name === name);
  const exact = ns ? `${ns}.${name}` : name;
  return named("field", exact, field?.title, field?.description);
}

/**
 * A Screener field from the screen field list: its served title. The list sends a field's name as
 * its label when it has no title, so a label equal to the name counts as no title.
 */
export function screenFieldName(
  fields: { name: string; prefixed_name?: string; label?: string; description?: string }[] | null | undefined,
  name: string,
): ServedName {
  const field = fields?.find((f) => f.name === name || f.prefixed_name === name);
  const title = field?.label && field.label !== field.name ? field.label : undefined;
  return named("field", name, title, field?.description);
}

/** An action: "Set a stop" for set_stop. */
export function actionName(authoring: Pick<V3Authoring, "actions"> | null | undefined, type: string): ServedName {
  const action = authoring?.actions.find((a) => a.type === type);
  return named("action", type, action?.title);
}

/** One of an action's fields: "Share to sell" for exit_fraction's fraction. */
export function actionFieldName(authoring: Pick<V3Authoring, "actions"> | null | undefined, type: string, field: string): ServedName {
  const meta = authoring?.actions.find((a) => a.type === type)?.fields.find((f) => f.name === field);
  return named("model_field", `${type}.${field}`, meta?.title);
}

/** An expression node: its served title, or the word the Spec gives it ("at least"); never its type. */
export function nodeName(authoring: Pick<V3Authoring, "nodes"> | null | undefined, type: string): ServedName {
  const node = authoring?.nodes.find((n) => n.type === type);
  return named("node", type, node?.title, node?.label);
}

/** A namespace: "Market" for mkt. */
export function namespaceName(authoring: Pick<V3Authoring, "namespaces"> | null | undefined, ns: string): ServedName {
  return named("namespace", ns, authoring?.namespaces?.find((n) => n.ns === ns)?.title);
}

/** A field of a model the author sets (allocation, schedule, parameter, rule options). */
export function modelFieldName(fields: V3FieldMeta[] | null | undefined, model: string, name: string): ServedName {
  return named("model_field", `${model}.${name}`, fields?.find((f) => f.name === name)?.title);
}
