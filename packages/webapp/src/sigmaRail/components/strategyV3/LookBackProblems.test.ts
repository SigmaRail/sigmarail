import { ApiError } from "../../api/httpErrors";
import { hasEmptySortKey, placeQueryProblems, placeShows, type QueryCheck } from "./LookBackProblems";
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

  it("another schema problem stays in the list below Keep", () => {
    const other = { code: "schema", path: `${PATH}.limit`, message: "Keep needs a number.", rule_id: null } as V3Diagnostic;
    expect(place(sortedBy(CLOSE), [other])).toEqual({ sort: [], rest: ["Keep needs a number."] });
  });
});
