import { isNotCompilable } from "../../api/httpErrors";
import { FieldProblem } from "../ruleFieldPicker/FieldNotice";
import { rowFieldTitles, rowFieldsIn } from "./plainFieldNames";
import { screenFieldsRead } from "./universeFields";
import { type V3Authoring, type V3Diagnostic, type V3Document, type V3Expr, type V3Query } from "./v3Document";

/** Check's code for a screen that looks back and reads a field it can't read then (ADR 0080 rule 5). */
const LOOK_BACK = "unsupported_look_back";

export const isLookBack = (problem: { code?: string }) => problem.code === LOOK_BACK;

/**
 * What each place of a query's results says when its own request was refused as not compilable
 * while Check reports a look-back problem (#1385): trying again can't help until the problem is fixed.
 */
export const LOOK_BACK_WAITS = {
  count: "The count can't run until the problem with looking back over past sessions is fixed.",
  membership: "This chart can't load until the problem with looking back over past sessions is fixed.",
  rows: "These rows can't load until the problem with looking back over past sessions is fixed.",
  charts: "These charts can't load until the problem with looking back over past sessions is fixed.",
};

/** A place that shows a query's results: the count, Membership over time, the rows, the conditions' charts. */
export type QueryPlace = keyof typeof LOOK_BACK_WAITS;

/**
 * What each place says while a sort key of the query has no field or formula (#1402 decision 5).
 * The server refuses the whole query then, so the place sends no request.
 */
export const EMPTY_SORT_KEY_WAITS: Record<QueryPlace, string> = {
  count: "The count can't run until the empty sort key is filled in or removed.",
  membership: "This chart can't load until the empty sort key is filled in or removed.",
  rows: "These rows can't load until the empty sort key is filled in or removed.",
  charts: "These charts can't load until the empty sort key is filled in or removed.",
};

/** Nothing is chosen here yet: null, empty text, a list of blanks, or an expression of only blanks. */
function isBlank(value: unknown): boolean {
  if (value == null || value === "") return true;
  if (Array.isArray(value)) return value.every(isBlank);
  if (typeof value !== "object") return false;
  const node = value as Record<string, unknown>;
  if (typeof node.type !== "string" || node.type === "lit") return false;
  // A field with no namespace is a mistake of its own, which Check names; it is not a key with nothing chosen.
  if (node.type === "ref") return isBlank(node.field);
  return Object.entries(node).every(([name, item]) => name === "type" || isBlank(item));
}

/**
 * The one test for "this sort key is empty" (#1402 decision 5): no field or formula is fully
 * chosen yet. That is what "+ add sort key" writes (a null `expr`), a key with no `expr`, "A field"
 * before one is picked, and a formula before anything is typed into it. A formula the author has
 * begun is not empty; its own problems show. The Spec's Check says the same of the same shapes.
 */
export const isEmptySortKey = (key: { expr?: unknown } | null | undefined): boolean => isBlank(key?.expr);

/** A sort key of the query itself is empty. Portfolio's own order stops none of these requests. */
export const hasEmptySortKey = (query: Pick<V3Query, "order_by"> | null | undefined) =>
  Boolean(query?.order_by?.some(isEmptySortKey));

/** The query without its empty sort keys: what a count is asked for, since an empty key reads nothing. */
export const withoutEmptySortKeys = <Q extends Pick<V3Query, "order_by">>(query: Q): Q =>
  hasEmptySortKey(query) ? { ...query, order_by: query.order_by.filter((key) => !isEmptySortKey(key)) } : query;

/**
 * What Check says of the query on screen. `pending`: it hasn't answered for this query yet.
 * `none`: it reports no look-back problem, or it failed, or the page runs no Check.
 */
export type QueryCheck = "pending" | "look-back" | "none";

/**
 * What a place shows: its own loading or results (`own`), that it is loading, a sentence with no
 * button (`waits`), or its ordinary failure with Try again (`failed`).
 */
export type PlaceShows = { kind: "own" } | { kind: "loading" } | { kind: "waits"; message: string } | { kind: "failed" };

/**
 * The one rule for what a place of a query's results shows, on Universe and on the Screener
 * (#1409, #1402 decisions 1, 2 and 5). A failure belongs to the query that was asked: once the
 * query on screen differs from it, the place is loading again.
 */
export function placeShows(
  place: QueryPlace,
  known: {
    /** The query on screen. */
    query: Pick<V3Query, "order_by"> | null | undefined;
    /** The place's request was for the query on screen, not for one before an edit. */
    asked: boolean;
    /** That request's failure, if it failed. */
    error: unknown;
    check: QueryCheck;
    /** The place already shows an answer that still holds for the query on screen (the count: all it depends on is the same). */
    holds?: boolean;
    /**
     * The place sends no request because Check reports another problem, and Check also reports a
     * look-back problem the request would be refused for all the same (the charts: one in the filter).
     */
    unaskedLookBack?: boolean;
  },
): PlaceShows {
  if (hasEmptySortKey(known.query)) return known.holds ? { kind: "own" } : { kind: "waits", message: EMPTY_SORT_KEY_WAITS[place] };
  if (known.unaskedLookBack) return { kind: "waits", message: LOOK_BACK_WAITS[place] };
  if (known.error == null) return { kind: "own" };
  if (!known.asked) return { kind: "loading" };
  if (!isNotCompilable(known.error)) return { kind: "failed" };
  if (known.check === "pending") return { kind: "loading" };
  return known.check === "look-back" ? { kind: "waits", message: LOOK_BACK_WAITS[place] } : { kind: "failed" };
}

export type PlacedProblems = {
  /** By condition: its place in a top-level `all`, or 0 for any other filter. */
  conditions: Map<number, V3Diagnostic[]>;
  sort: V3Diagnostic[];
  columns: { name: string; problems: V3Diagnostic[] }[];
  /** Every other problem, and any whose place can't be told. */
  rest: V3Diagnostic[];
};

/**
 * Puts each look-back problem at what reads the field. Check reports the filter as a whole and
 * names the field only by its title, so the conditions themselves say which of them read it.
 * An empty sort key's problem goes under Sort by too, for as long as that key is empty.
 */
export function placeQueryProblems(
  diagnostics: V3Diagnostic[],
  { query, path, doc, authoring }: { query: V3Query; path: string; doc: V3Document; authoring: V3Authoring }
): PlacedProblems {
  const placed: PlacedProblems = { conditions: new Map(), sort: [], columns: [], rest: [] };
  const titles = rowFieldTitles(authoring);
  const where = query.where;
  const items = where?.type === "all" && Array.isArray(where.items) ? (where.items as V3Expr[]) : where ? [where] : [];
  const read = items.map((item) => screenFieldsRead(doc, item));

  /**
   * The field a message names: the longest title in it, since one title can hold another. Two fields
   * can share a title; when the filter reads both, the message doesn't say which, so neither is named.
   */
  const named = (message: string) => {
    const [first, second] = [...new Set(read.flatMap((fields) => [...fields]))]
      .filter((field) => titles.has(field) && message.includes(titles.get(field)!))
      .sort((a, b) => titles.get(b)!.length - titles.get(a)!.length);
    return first && second && titles.get(first) === titles.get(second) ? undefined : first;
  };

  /** The sort key a problem is on, when the problem is on its whole expression. */
  const sortKeyOf = (problem: V3Diagnostic) => {
    const at = problem.path.startsWith(`${path}.order_by[`) ? /^\[(\d+)\]\.expr$/.exec(problem.path.slice(`${path}.order_by`.length)) : null;
    return at ? query.order_by[Number(at[1])] : undefined;
  };

  for (const problem of diagnostics) {
    const column = problem.path.startsWith(`${path}.fields.`) ? problem.path.slice(`${path}.fields.`.length) : null;
    const sortKey = sortKeyOf(problem);
    if (problem.code === "schema" && sortKey && isEmptySortKey(sortKey)) placed.sort.push(problem);
    else if (!isLookBack(problem)) placed.rest.push(problem);
    else if (problem.path === `${path}.where`) {
      const field = named(problem.message);
      const readers = read.flatMap((fields, i) => (field && fields.has(field) ? [i] : []));
      for (const i of readers) placed.conditions.set(i, [...(placed.conditions.get(i) ?? []), problem]);
      if (!readers.length) placed.rest.push(problem);
    } else if (problem.path.startsWith(`${path}.order_by[`)) placed.sort.push(problem);
    else if (column !== null && column in query.fields) {
      const known = placed.columns.find(({ name }) => name === column);
      if (known) known.problems.push(problem);
      else placed.columns.push({ name: column, problems: [problem] });
    } else placed.rest.push(problem);
  }
  return placed;
}

/** Problems at what they are about; `column` names a column the message's title doesn't. */
export function LookBackProblems({
  problems = [],
  column,
  className,
}: {
  problems?: V3Diagnostic[];
  column?: string;
  className?: string;
}) {
  if (!problems.length) return null;
  return (
    <div role="alert" className={className}>
      {column ? <p className="text-[13px] font-semibold text-ink [overflow-wrap:anywhere]">{column}</p> : null}
      <ul className="space-y-1">
        {problems.map((problem) => (
          <li key={`${problem.path} ${problem.message}`} data-diagnostic-path={problem.path}>
            <FieldProblem text={problem.message} />
          </li>
        ))}
      </ul>
    </div>
  );
}

/** A column's own name, where its problem's message can't point to it: computed, or named by the author. */
export function columnNameToShow(query: V3Query, name: string): string | undefined {
  const expr = query.fields[name];
  return expr?.type === "ref" && rowFieldsIn(expr).has(name) ? undefined : name;
}
