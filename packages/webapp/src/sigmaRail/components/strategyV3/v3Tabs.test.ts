import { readFileSync } from "fs";
import { join } from "path";
import type { V3Document } from "./v3Document";
import { describeTabChanges } from "./v3Tabs";

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const example = JSON.parse(readFileSync(join(SPEC, "examples/v3/liquid-rs-leaders.json"), "utf-8")) as V3Document;
const withParam = (doc: V3Document, name: string, value: number): V3Document =>
  ({ ...doc, params: { ...doc.params, [name]: { ...doc.params[name]!, value } } }) as V3Document;

describe("describeTabChanges (issue #476)", () => {
  it("gives a parameter's old and new value", () => {
    expect(describeTabChanges(example, withParam(example, "min_rs", 85))).toBe("min_rs 80 → 85");
  });

  it("names a renamed strategy and caps the list", () => {
    let theirs = { ...example, name: "New name" } as V3Document;
    for (const [name, value] of [["min_rs", 85], ["exit_rs", 60], ["max_names", 12]] as const) theirs = withParam(theirs, name, value);
    expect(describeTabChanges(example, theirs)).toMatch(/^.+, .+, .+, 1 more$/);
    expect(describeTabChanges(example, theirs, 10)).toContain("name “New name”");
  });

  it("says nothing when nothing changed", () => {
    expect(describeTabChanges(example, example)).toBe("");
  });
});
