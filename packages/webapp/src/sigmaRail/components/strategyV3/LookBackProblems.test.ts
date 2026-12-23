import { placeLookBackProblems } from "./LookBackProblems";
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
  const { conditions, rest } = placeLookBackProblems([problem(title)], { query, path: PATH, doc, authoring });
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
