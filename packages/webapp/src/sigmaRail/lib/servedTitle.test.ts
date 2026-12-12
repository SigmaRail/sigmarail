import { readFileSync } from "fs";
import { join } from "path";
import type { V3Authoring } from "../components/strategyV3/v3Document";
import {
  actionFieldName,
  actionName,
  clearMissingTitles,
  fieldName,
  missingTitles,
  modelFieldName,
  namespaceName,
  nodeName,
  plainCode,
} from "./servedTitle";

const AUTHORING = {
  actions: [{ type: "set_stop", title: "Set a stop", fields: [{ name: "price", title: "Stop price", required: true, kind: "expr" }], terminal: false, doc: null }],
  nodes: [
    { type: "gte", returns: "bool", fields: [], label: "is at least" },
    { type: "lag", returns: "number", fields: [] },
  ],
  fields: [
    { ns: "row", name: "rs_rating", type: "number", basis: "", title: "Relative strength rating" },
    { ns: "row", name: "fwd_eps_1y", type: "number", basis: "", description: "Forward EPS, one year" },
    { ns: "row", name: "build_id", type: "string", basis: "" },
  ],
  namespaces: [{ ns: "mkt", title: "Market" }],
} as unknown as V3Authoring;

beforeEach(() => clearMissingTitles());

describe("one lookup for the name a person reads (#1004)", () => {
  it("gives each kind's served title, with the exact name kept for hover", () => {
    expect(fieldName(AUTHORING, "row", "rs_rating")).toEqual({ text: "Relative strength rating", exact: "row.rs_rating", source: "title" });
    expect(actionName(AUTHORING, "set_stop")).toEqual({ text: "Set a stop", exact: "set_stop", source: "title" });
    expect(actionFieldName(AUTHORING, "set_stop", "price")).toEqual({ text: "Stop price", exact: "set_stop.price", source: "title" });
    expect(namespaceName(AUTHORING, "mkt")).toEqual({ text: "Market", exact: "mkt", source: "title" });
    expect(modelFieldName([{ name: "max_positions", title: "Most positions held", required: true, kind: "int" } as never], "allocation", "max_positions"))
      .toEqual({ text: "Most positions held", exact: "allocation.max_positions", source: "title" });
    expect(missingTitles()).toEqual([]);
  });

  it("falls back to the served comment, then to the exact name marked as a gap, and never swaps underscores for spaces", () => {
    expect(fieldName(AUTHORING, "row", "fwd_eps_1y")).toEqual({ text: "Forward EPS, one year", exact: "row.fwd_eps_1y", source: "comment" });
    expect(nodeName(AUTHORING, "gte")).toEqual({ text: "is at least", exact: "gte", source: "comment" });
    expect(fieldName(AUTHORING, "row", "build_id")).toEqual({ text: "row.build_id", exact: "row.build_id", source: "none" });
    expect(nodeName(AUTHORING, "lag")).toEqual({ text: "lag", exact: "lag", source: "none" });
    expect(actionName(null, "exit_fraction")).toEqual({ text: "exit_fraction", exact: "exit_fraction", source: "none" });
    expect(missingTitles()).toEqual([
      { kind: "action", name: "exit_fraction" },
      { kind: "field", name: "row.build_id" },
      { kind: "node", name: "lag" },
    ]);
  });
});

/**
 * The #1004 gap list: against the Spec's own authoring fixture, the names a person could meet with
 * no served title or word. The test fails when the list grows; shrink it as the Spec serves titles.
 */
const NODES_WITH_NO_PLAIN_NAME = [
  "abs", "all", "any", "as_raw", "coalesce", "count", "if", "in", "is_known", "lag",
  "lit", "max", "min", "not", "pow", "rank", "ref", "since", "value_at", "window",
];

describe("the gap list against the Spec's authoring fixture (#1004)", () => {
  const authoring = JSON.parse(
    readFileSync(join(__dirname, "../../../../sigmarail-spec/tests/fixtures/editing/authoring.json"), "utf8"),
  ) as V3Authoring;

  it("has a title for every action, action field, namespace and field, and names the nodes that still have none", () => {
    for (const action of authoring.actions) {
      actionName(authoring, action.type);
      for (const field of action.fields) actionFieldName(authoring, action.type, field.name);
    }
    for (const ns of authoring.namespaces ?? []) namespaceName(authoring, ns.ns);
    for (const field of authoring.fields) fieldName(authoring, field.ns, field.name);
    for (const node of authoring.nodes) nodeName(authoring, node.type);
    expect(missingTitles()).toEqual(NODES_WITH_NO_PLAIN_NAME.map((name) => ({ kind: "node", name })));
  });
});

describe("a recorded code with no served words (#1004)", () => {
  it("keeps a plain word and marks any other code, never swapping underscores for spaces", () => {
    expect(plainCode("slippage")).toBe("slippage");
    expect(plainCode("slippage_bps")).toBe("slippage_bps (no plain name yet)");
  });
});
