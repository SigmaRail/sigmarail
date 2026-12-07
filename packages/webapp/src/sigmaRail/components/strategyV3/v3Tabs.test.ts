import { readFileSync } from "fs";
import { join } from "path";
import type { V3Document } from "./v3Document";
import { describeTabChanges, mergeOtherTab } from "./v3Tabs";

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const example = JSON.parse(readFileSync(join(SPEC, "examples/v3/liquid-rs-leaders.json"), "utf-8")) as V3Document;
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
});

describe("mergeOtherTab (issue #476)", () => {
  it("takes only the items the other tab edited, whichever saves the tabs started from", () => {
    // This tab has taken in a newer save (max_names 12) the other tab has not seen yet.
    const newerSave = withParam(example, "max_names", 12);
    const mine = { ...newerSave, name: "Mine" } as V3Document;
    const theirs = withParam(example, "min_rs", 85);
    const result = mergeOtherTab(newerSave, mine, example, theirs);
    expect(result.conflicts).toEqual([]);
    expect(result.document.name).toBe("Mine");
    expect(result.document.params.max_names).toMatchObject({ value: 12 });
    expect(result.document.params.min_rs).toMatchObject({ value: 85 });
    expect([...result.changed]).toEqual(["params.min_rs"]);
  });

  it("turns an item both tabs edited differently into a conflict", () => {
    const mine = withParam(example, "min_rs", 90);
    const result = mergeOtherTab(example, mine, example, withParam(example, "min_rs", 85));
    expect(result.conflicts.map((c) => c.key)).toEqual(["params.min_rs"]);
  });
});
