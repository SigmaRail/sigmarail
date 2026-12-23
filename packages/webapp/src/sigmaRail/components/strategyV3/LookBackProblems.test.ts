import { readFileSync } from "fs";
import { join } from "path";

import { ApiError } from "../../api/httpErrors";
import { hasEmptySortKey, isEmptySortKey, placeQueryProblems, placeShows, type QueryCheck, withoutEmptySortKeys } from "./LookBackProblems";
import { blankV3Document, type V3Authoring, type V3Diagnostic, type V3Document, type V3Expr, type V3Query } from "./v3Document";

const PATH = "universe.query";
const STAGE = "Sessions in the current stage (sessions)";
/** Three fields with one title, and a fourth whose title holds that one. */
const authoring = {
  nodes: [{ type: "gte", returns: "bool", fields: [] }],
  fields: [
    { ns: "row", name: "days_in_stage", title: STAGE, type: "number" },
    { ns: "row", name: "stage_duration", title: STAGE, type: "number" },
    { ns: "row", name: "stage_sessions", title: STAGE, type: "number" },
    { ns: "row", name: "prior_stage_days", title: `${STAGE}, before this one`, type: "number" },
    { ns: "row", name: "close", title: "Close", type: "number" },
  ],
  actions: [],
  slots: [],
} as unknown as V3Authoring;

const reads = (field: string): V3Expr => ({ type: "gte", left: { type: "ref", ns: "row", field }, right: { type: "lit", value: 5 } });
const message = (title: string) => `Universe can't use ${title} while it also looks back over past sessions.`;
const problem = (title: string): V3Diagnostic =>
  ({ code: "unsupported_look_back", path: `${PATH}.where`, message: message(title), rule_id: null }) as V3Diagnostic;

/** Where the problem naming `title` goes, in a screen whose conditions read `fields` in turn. */
function placed(title: string, fields: string[]) {
  const blank = blankV3Document("q");
  const query: V3Query = { ...blank.universe.query!, where: { type: "all", items: fields.map(reads) } };
  const doc: V3Document = { ...blank, universe: { ...blank.universe, query } };
  const { conditions, rest } = placeQueryProblems([problem(title)], { query, path: PATH, doc, authoring });
  return { conditions: [...conditions].map(([i, problems]) => [i, problems.map((p) => p.message)]), rest: rest.map((p) => p.message) };
}

describe("a look-back problem whose field's title isn't its own alone", () => {
  // Each order of the three, so the answer doesn't rest on which the filter reads first.
  it.each([
    [["days_in_stage", "stage_duration", "stage_sessions"]],
    [["stage_sessions", "days_in_stage", "stage_duration"]],
    [["stage_duration", "stage_sessions", "days_in_stage"]],
  ])("three fields with one title (%j): under none of them", (fields) => {
    expect(placed(STAGE, ["close", ...fields])).toEqual({ conditions: [], rest: [message(STAGE)] });
  });

  it("two fields share a title that is part of a third's: the longer title names the third alone", () => {
    const fields = ["days_in_stage", "prior_stage_days", "stage_duration"];
    expect(placed(`${STAGE}, before this one`, fields)).toEqual({
      conditions: [[1, [message(`${STAGE}, before this one`)]]],
      rest: [],
    });
  });

  it("two fields share a title that is part of a third's: the shared title names neither of the two", () => {
    const fields = ["days_in_stage", "prior_stage_days", "stage_duration"];
    expect(placed(STAGE, fields)).toEqual({ conditions: [], rest: [message(STAGE)] });
  });

  it("one field of the shared title, beside the longer one: the shared title names it", () => {
    expect(placed(STAGE, ["prior_stage_days", "stage_sessions"])).toEqual({ conditions: [[1, [message(STAGE)]]], rest: [] });
  });
});

const CLOSE: V3Expr = { type: "ref", ns: "row", field: "close" };
const sortedBy = (...exprs: (V3Expr | null)[]): V3Query => ({
  ...blankV3Document("q").universe.query!,
  order_by: exprs.map((expr) => ({ expr, direction: "desc" as const })),
});

describe("what a place shows (#1409, #1402 decisions 1 and 5)", () => {
  const refused = new ApiError("A look-back screen reads the screener only.", 400, {
    diagnostics: [{ code: "not_compilable", path: "universe.query", message: "A look-back screen reads the screener only." }],
  });
  const timedOut = new ApiError("Gateway Timeout", 504, null);
  const query = sortedBy(CLOSE);
  const shows = (known: { asked?: boolean; error?: unknown; check?: QueryCheck; query?: V3Query; holds?: boolean }) =>
    placeShows("rows", { query, asked: true, error: null, check: "none", ...known });

  it("no failure: the place shows its own results or loading", () => {
    expect(shows({})).toEqual({ kind: "own" });
    expect(shows({ asked: false, check: "look-back" })).toEqual({ kind: "own" });
  });

  it("the query on screen isn't the one that failed: loading, whatever the failure", () => {
    expect(shows({ asked: false, error: refused, check: "look-back" })).toEqual({ kind: "loading" });
    expect(shows({ asked: false, error: timedOut })).toEqual({ kind: "loading" });
  });

  it("refused as not compilable, and Check hasn't answered for it: loading", () => {
    expect(shows({ error: refused, check: "pending" })).toEqual({ kind: "loading" });
  });

  it("refused as not compilable, and Check reports a look-back problem: the place's sentence", () => {
    expect(shows({ error: refused, check: "look-back" })).toEqual({
      kind: "waits",
      message: "These rows can't load until the problem with looking back over past sessions is fixed.",
    });
  });

  it("refused as not compilable, and Check reports no look-back problem: the ordinary failure", () => {
    expect(shows({ error: refused, check: "none" })).toEqual({ kind: "failed" });
  });

  it("any other failure of this query: the ordinary failure, also while Check runs or reports a look-back problem", () => {
    expect(shows({ error: timedOut, check: "pending" })).toEqual({ kind: "failed" });
    expect(shows({ error: timedOut, check: "look-back" })).toEqual({ kind: "failed" });
  });

  it.each([
    ["count", "The count can't run until the empty sort key is filled in or removed."],
    ["membership", "This chart can't load until the empty sort key is filled in or removed."],
    ["rows", "These rows can't load until the empty sort key is filled in or removed."],
    ["charts", "These charts can't load until the empty sort key is filled in or removed."],
  ] as const)("an empty sort key: %s says its sentence, before a look-back problem's", (place, message) => {
    const known = { query: sortedBy(CLOSE, null), asked: true, error: refused, check: "look-back" as const };
    expect(placeShows(place, known)).toEqual({ kind: "waits", message });
    expect(placeShows(place, { ...known, error: null, check: "none" })).toEqual({ kind: "waits", message });
  });

  it("an empty sort key: what the place already holds for this query stays", () => {
    expect(shows({ query: sortedBy(null), holds: true })).toEqual({ kind: "own" });
  });

  it("a sort key is empty when it has no field or formula", () => {
    expect(hasEmptySortKey(sortedBy(CLOSE, null))).toBe(true);
    expect(hasEmptySortKey(sortedBy(CLOSE))).toBe(false);
    expect(hasEmptySortKey(sortedBy())).toBe(false);
    expect(hasEmptySortKey(null)).toBe(false);
  });

  it("Check reports a look-back problem the place sends no request for: its sentence, not loading for good", () => {
    const message = "These charts can't load until the problem with looking back over past sessions is fixed.";
    const known = { query, asked: true, error: null, check: "look-back" as const };
    expect(placeShows("charts", { ...known, unaskedLookBack: true })).toEqual({ kind: "waits", message });
    expect(placeShows("charts", known)).toEqual({ kind: "own" });
    // An empty sort key is said first.
    expect(placeShows("charts", { ...known, query: sortedBy(null), unaskedLookBack: true })).toEqual({
      kind: "waits",
      message: "These charts can't load until the empty sort key is filled in or removed.",
    });
  });
});

/** The shapes the Spec's Check reads the same way; its tests read this list too. */
const SHAPES = JSON.parse(
  readFileSync(join(__dirname, "../../../../../sigmarail-spec/tests/fixtures/sort-key-shapes.json"), "utf-8"),
) as Record<"empty" | "not_empty", Array<{ name: string; expr: unknown }>>;

describe("a sort key is empty until its field or formula is chosen (#1409)", () => {
  const key = (expr: unknown) => ({ expr, direction: "desc" }) as V3Query["order_by"][number];

  it.each(SHAPES.empty.map(({ name, expr }) => [name, expr]))("as the Spec reads it, %s: empty", (_, expr) => {
    expect(isEmptySortKey(key(expr))).toBe(true);
  });
  it.each(SHAPES.not_empty.map(({ name, expr }) => [name, expr]))("as the Spec reads it, %s: not empty", (_, expr) => {
    expect(isEmptySortKey(key(expr))).toBe(false);
  });

  // What "Choose…" writes for each choice before anything is picked or typed.
  it.each([
    ["no choice yet", null],
    ["“A field”, no field picked", { type: "ref", ns: null, field: null }],
    ["a field reference with a namespace and no name", { type: "ref", ns: "row", field: null }],
    ["a field reference with an empty name", { type: "ref", ns: "row", field: "" }],
    ["“Plus (+)”, nothing typed", { type: "add", left: null, right: null }],
    ["“Larger of”, nothing typed", { type: "max", args: [null, null] }],
    ["“All of”, nothing added", { type: "all", items: [] }],
    ["“Plus (+)” of two unpicked fields", { type: "add", left: { type: "ref", ns: null, field: null }, right: null }],
  ])("%s: empty", (_, expr) => {
    expect(isEmptySortKey(key(expr))).toBe(true);
  });

  it("a key with no `expr` at all is empty", () => {
    expect(isEmptySortKey({ direction: "desc" } as V3Query["order_by"][number])).toBe(true);
  });

  it.each([
    ["a field", CLOSE],
    ["a half-written formula", { type: "add", left: CLOSE, right: null }],
    ["a formula with one argument typed", { type: "max", args: [null, { type: "lit", value: 5 }] }],
    ["“A value”, which the author may mean as empty text", { type: "lit", value: "" }],
    ["something that isn't an expression", {}],
  ])("%s: not empty", (_, expr) => {
    expect(isEmptySortKey(key(expr))).toBe(false);
  });

  it("a query without its empty sort keys keeps the others in order, and is itself when none is empty", () => {
    const ticker: V3Expr = { type: "ref", ns: "row", field: "ticker" };
    const mixed = sortedBy(CLOSE, null, { type: "ref", ns: null, field: null } as unknown as V3Expr, ticker);
    expect(withoutEmptySortKeys(mixed).order_by.map((sortKey) => sortKey.expr)).toEqual([CLOSE, ticker]);
    const full = sortedBy(CLOSE, ticker);
    expect(withoutEmptySortKeys(full)).toBe(full);
  });
});

describe("the empty sort key's problem (#1402 decision 5)", () => {
  const EMPTY = "This sort key is empty. Choose a field or a formula, or remove it.";
  const emptyKey = (i: number): V3Diagnostic => ({ code: "schema", path: `${PATH}.order_by[${i}].expr`, message: EMPTY, rule_id: null }) as V3Diagnostic;
  const place = (query: V3Query, problems: V3Diagnostic[]) => {
    const doc: V3Document = { ...blankV3Document("q"), universe: { ...blankV3Document("q").universe, query } };
    const { sort, rest } = placeQueryProblems(problems, { query, path: PATH, doc, authoring });
    return { sort: sort.map((p) => p.message), rest: rest.map((p) => p.message) };
  };

  it("goes under Sort by, not in the list below Keep", () => {
    expect(place(sortedBy(CLOSE, null), [emptyKey(1)])).toEqual({ sort: [EMPTY], rest: [] });
  });

  it.each([
    ["a key with no `expr`", [{ direction: "desc" }]],
    ["“A field” with no field picked", [{ expr: { type: "ref", ns: null, field: null }, direction: "desc" }]],
  ])("%s: under Sort by too", (_, order_by) => {
    const query = { ...sortedBy(), order_by } as unknown as V3Query;
    expect(place(query, [emptyKey(0)])).toEqual({ sort: [EMPTY], rest: [] });
  });

  it("a schema problem on a key that isn't empty stays in the list below Keep", () => {
    const half = sortedBy({ type: "add", left: CLOSE, right: null } as unknown as V3Expr);
    const raw = { ...emptyKey(0), message: "Input should be a valid dictionary or object" };
    expect(place(half, [raw])).toEqual({ sort: [], rest: ["Input should be a valid dictionary or object"] });
  });

  it("another schema problem stays in the list below Keep", () => {
    const other = { code: "schema", path: `${PATH}.limit`, message: "Keep needs a number.", rule_id: null } as V3Diagnostic;
    expect(place(sortedBy(CLOSE), [other])).toEqual({ sort: [], rest: ["Keep needs a number."] });
  });
});
