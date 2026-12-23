import { FieldProblem } from "../ruleFieldPicker/FieldNotice";
import { rowFieldTitles, rowFieldsIn } from "./plainFieldNames";
import { screenFieldsRead } from "./universeFields";
import { type V3Authoring, type V3Diagnostic, type V3Document, type V3Expr, type V3Query } from "./v3Document";

/** Check's code for a screen that looks back and reads a field it can't read then (ADR 0080 rule 5). */
const LOOK_BACK = "unsupported_look_back";

export const isLookBack = (problem: V3Diagnostic) => problem.code === LOOK_BACK;

/**
 * What each part of Universe says when its own request was refused as not compilable while Check
 * reports a look-back problem (#1385): trying again can't help until the problem is fixed.
 */
export const LOOK_BACK_WAITS = {
  count: "The count can't run until the problem with looking back over past sessions is fixed.",
  membership: "This chart can't load until the problem with looking back over past sessions is fixed.",
  rows: "These rows can't load until the problem with looking back over past sessions is fixed.",
  charts: "These charts can't load until the problem with looking back over past sessions is fixed.",
};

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
 */
export function placeLookBackProblems(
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

  for (const problem of diagnostics) {
    const column = problem.path.startsWith(`${path}.fields.`) ? problem.path.slice(`${path}.fields.`.length) : null;
    if (!isLookBack(problem)) placed.rest.push(problem);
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

/** Look-back problems at what reads the field; `column` names a column the message's title doesn't. */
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
