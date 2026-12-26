import { readFileSync } from "fs";
import { join } from "path";
import type { V3Document } from "./v3Document";
import { describeTabChanges, mergeOtherTab } from "./v3Tabs";
import { describeItemKey } from "./v3Merge";

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const example = JSON.parse(readFileSync(join(SPEC, "examples/v3/liquid-rs-leaders.json"), "utf-8")) as V3Document;
/** `base` has a param, a def and an Alpha rule that are each named `order`. */
const namedOrder = JSON.parse(readFileSync(join(SPEC, "tests/fixtures/editing/merge-named-order.json"), "utf-8")) as {
  base: V3Document;
  mine: V3Document;
  theirs: V3Document;
};
const withParam = (doc: V3Document, name: string, value: number): V3Document =>
  ({ ...doc, params: { ...doc.params, [name]: { ...doc.params[name]!, value } } }) as V3Document;

describe("describeTabChanges (issue #476)", () => {
  it("gives a parameter's old and new value", () => {
    expect(describeTabChanges(example, withParam(example, "min_rs", 85), example)).toBe("min_rs 80 → 85");
  });

  it("names a renamed strategy and caps the list", () => {
    let theirs = { ...example, name: "New name" } as V3Document;
    for (const [name, value] of [["min_rs", 85], ["exit_rs", 60], ["max_names", 12]] as const) theirs = withParam(theirs, name, value);
    expect(describeTabChanges(example, theirs, example)).toMatch(/^.+, .+, .+, 1 more$/);
    expect(describeTabChanges(example, theirs, example, 10)).toContain("name “New name”");
  });

  it("says nothing when nothing changed", () => {
    expect(describeTabChanges(example, example, example)).toBe("");
  });

  it("leaves out what this tab already has", () => {
    const theirs = withParam(withParam(example, "min_rs", 85), "exit_rs", 60);
    expect(describeTabChanges(example, theirs, withParam(example, "min_rs", 85))).toBe("exit_rs 70 → 60");
  });

  it("reads from the value this tab holds, saved or not (#548)", () => {
    // This tab holds an unsaved 82; the other tab changed the saved 80 to 85.
    expect(describeTabChanges(example, withParam(example, "min_rs", 85), withParam(example, "min_rs", 82))).toBe(
      "min_rs 82 → 85",
    );
  });
});

describe("items named order (#1511)", () => {
  const { base, mine, theirs } = namedOrder;

  it("names another tab's change to a param, a def and a rule named order", () => {
    expect(describeTabChanges(base, mine, base)).toBe("Alpha rule “order”, order 90 → 95");
    expect(describeTabChanges(base, theirs, base)).toBe("Definition order, Portfolio rule “p2”");
  });

  it("still leaves out a slot's own rule order", () => {
    const moved = { ...base, alpha: { rules: [...base.alpha.rules].reverse() } } as V3Document;
    expect(describeTabChanges(base, moved, base)).toBe("");
  });

  it("keeps all three when another tab's edits are loaded into this one", () => {
    const { document, conflicts } = mergeOtherTab(mine, base, theirs);
    expect(conflicts).toEqual([]);
    expect(document.params.order).toMatchObject({ value: 95 });
    expect(document.defs.order).toMatchObject({ type: "gt" });
    expect(document.alpha.rules.map((r) => r.id)).toEqual(["a1", "order"]);
  });
});

describe("mergeOtherTab (issue #476)", () => {
  it("takes only the items the other tab edited, whichever saves the tabs started from", () => {
    // This tab has taken in a newer save (max_names 12) the other tab has not seen yet.
    const newerSave = withParam(example, "max_names", 12);
    const mine = { ...newerSave, name: "Mine" } as V3Document;
    const theirs = withParam(example, "min_rs", 85);
    const result = mergeOtherTab(mine, example, theirs);
    expect(result.conflicts).toEqual([]);
    expect(result.document.name).toBe("Mine");
    expect(result.document.params.max_names).toMatchObject({ value: 12 });
    expect(result.document.params.min_rs).toMatchObject({ value: 85 });
    expect([...result.changed]).toEqual(["params.min_rs"]);
  });

  it("turns an item both tabs edited differently into a conflict", () => {
    const mine = withParam(example, "min_rs", 90);
    const result = mergeOtherTab(mine, example, withParam(example, "min_rs", 85));
    expect(result.conflicts.map((c) => c.key)).toEqual(["params.min_rs"]);
  });

  it("does not replace a newer saved value with their stale edit without a conflict", () => {
    // This tab has taken in a save with min_rs 90; the other tab edited min_rs from 80 to 85.
    const mine = withParam(example, "min_rs", 90);
    const result = mergeOtherTab(mine, example, withParam(example, "min_rs", 85));
    expect(result.conflicts).toEqual([expect.objectContaining({ key: "params.min_rs", base: expect.objectContaining({ value: 80 }) })]);
  });

  it("adds and removes rules the other tab added or removed", () => {
    const rules = example.alpha.rules;
    const theirs = { ...example, alpha: { ...example.alpha, rules: rules.slice(1) } } as V3Document;
    const result = mergeOtherTab({ ...example, name: "Mine" } as V3Document, example, theirs);
    expect(result.conflicts).toEqual([]);
    expect(result.document.alpha.rules.map((r) => r.id)).toEqual(rules.slice(1).map((r) => r.id));
    expect(result.document.name).toBe("Mine");
  });
});

describe("describeTabChanges for the Universe query (issue #513)", () => {
  const withQuery = (patch: Record<string, unknown>): V3Document =>
    ({ ...example, universe: { ...example.universe, query: { ...example.universe.query, ...patch } } }) as V3Document;

  // The example has no limit of its own.
  const limited = withQuery({ limit: { type: "lit", value: 100 } });

  it("gives the limit's old and new value, not just the area", () => {
    expect(describeTabChanges(limited, withQuery({ limit: { type: "lit", value: 40 } }), limited)).toBe("limit 100 → 40");
  });

  it("names the part of the query that changed", () => {
    expect(describeTabChanges(example, withQuery({ where: null }), example)).toBe("Universe filters");
    expect(describeTabChanges(limited, withQuery({ limit: null }), limited)).toBe("limit 100 → none");
  });
});

describe("allocation and query parts by their served names (#1004)", () => {
  const ALLOCATION = [{ name: "max_positions", title: "Most positions", required: true, kind: "expr" }] as never;
  const withMax = (value: number): V3Document =>
    ({
      ...example,
      portfolio: { ...example.portfolio, allocation: { ...example.portfolio.allocation, max_positions: { type: "lit", value } } },
    }) as V3Document;

  it("names an allocation change by the field's served title", () => {
    expect(describeTabChanges(withMax(5), withMax(6), withMax(5), 3, ALLOCATION)).toBe("Most positions 5 → 6");
    expect(describeItemKey("portfolio.allocation.max_positions", ALLOCATION)).toBe("Allocation: Most positions");
  });

  it("marks a name with no served title instead of swapping its underscores for spaces", () => {
    expect(describeItemKey("portfolio.allocation.cash_buffer")).toBe("Allocation: allocation.cash_buffer (no plain name yet)");
  });
});
