import { readFileSync } from "fs";
import { join } from "path";
import type { V3Document } from "./v3Document";
import { currentDescriptions, currentDiagnostics, itemOfPath, markUpdating } from "./v3Descriptions";

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const example = JSON.parse(readFileSync(join(SPEC, "examples/v3/liquid-rs-leaders.json"), "utf-8")) as V3Document;
const withLimit = (doc: V3Document, value: number): V3Document =>
  ({ ...doc, universe: { ...doc.universe, query: { ...doc.universe.query, limit: { type: "lit", value } } } }) as V3Document;

describe("itemOfPath (issue #513)", () => {
  it.each([
    ["universe.query.limit", "universe.query"],
    ["universe.query.order_by[0].expr", "universe.query"],
    ["alpha.rules[id=a1].when", "alpha.rule.a1"],
    ["risk.rules[id=r2].then[0].price", "risk.rule.r2"],
    ["portfolio.rule.p1", "portfolio.rule.p1"],
    ["portfolio.allocation.max_weight", "portfolio.allocation.max_weight"],
    ["defs.trend", "defs.trend"],
    ["somewhere.else", null],
  ])("maps %s to %s", (path, item) => {
    expect(itemOfPath(path)).toBe(item);
  });
});

describe("currentDescriptions (issue #513)", () => {
  const described = { "universe.query.limit": "100", "alpha.rules[id=a1].when": "rs above 80", "somewhere.else": "x" };

  it("keeps every description for the checked document", () => {
    expect(currentDescriptions(described, example, example)).toBe(described);
    expect(currentDescriptions(described, example, { ...example })).toBe(described);
  });

  it("drops descriptions of items changed since the check, and those it cannot place", () => {
    expect(currentDescriptions(described, example, withLimit(example, 40))).toEqual({ "alpha.rules[id=a1].when": "rs above 80" });
  });

  it("while a check runs, keeps a changed item's last description marked as updating (#871)", () => {
    expect(currentDescriptions(described, example, withLimit(example, 40), markUpdating)).toEqual({
      "universe.query.limit": "100 (updating…)",
      "alpha.rules[id=a1].when": "rs above 80",
      "somewhere.else": "x (updating…)",
    });
  });
});

describe("currentDiagnostics (issue #513)", () => {
  it("holds back diagnostics on changed items until the next check, and keeps the rest", () => {
    const diagnostics = [
      { code: "x", path: "universe.query.limit", message: "limit must be positive" },
      { code: "y", path: "alpha.rules[id=a1].when", message: "unknown field" },
      { code: "z", path: "execution", message: "no Execution rules" },
    ];
    expect(currentDiagnostics(diagnostics, example, example)).toBe(diagnostics);
    expect(currentDiagnostics(diagnostics, example, withLimit(example, 40)).map((d) => d.code)).toEqual(["y", "z"]);
  });
});

describe("a rule's sentence while the next check runs (#871)", () => {
  it("is kept, marked as updating, only when asked", () => {
    expect(markUpdating("Buy when it breaks out")).toBe("Buy when it breaks out (updating…)");
    expect(markUpdating("Buy (updating…)")).toBe("Buy (updating…)");
  });
});
