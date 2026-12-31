import { readFileSync, readdirSync } from "fs";
import { join } from "path";
import type { V3Document } from "./v3Document";
import { canonical, changedItems, fromItems, items, mergeDocuments, reconcileRemote, resolveConflicts } from "./v3Merge";

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const FIXTURES = join(SPEC, "tests/fixtures/editing");
const EXAMPLES = join(SPEC, "examples/v3");

const read = <T>(path: string): T => JSON.parse(readFileSync(path, "utf-8")) as T;
const exampleNames = readdirSync(EXAMPLES)
  .filter((f) => f.endsWith(".json") && f !== "manifest.json")
  .map((f) => f.replace(/\.json$/, ""));

type MergeFixture = {
  description: string;
  base: V3Document;
  mine: V3Document;
  theirs: V3Document;
  expected: { document: V3Document; conflicts: string[] };
};
const mergeFixtures = readdirSync(FIXTURES)
  .filter((f) => f.startsWith("merge-"))
  .map((f) => [f, read<MergeFixture>(join(FIXTURES, f))] as const);

describe("items (design section 2)", () => {
  it.each(exampleNames)("%s matches the Spec fixture", (name) => {
    const doc = read<V3Document>(join(EXAMPLES, `${name}.json`));
    const expected = read<Record<string, unknown>>(join(FIXTURES, `items-${name}.json`));
    expect(Object.keys(items(doc)).sort()).toEqual(Object.keys(expected).sort());
    expect(canonical(items(doc))).toEqual(canonical(expected));
  });

  it.each(exampleNames)("%s rebuilds from its items", (name) => {
    const doc = read<V3Document>(join(EXAMPLES, `${name}.json`));
    expect(fromItems(items(doc), Object.keys(doc.params), Object.keys(doc.defs))).toEqual(doc);
  });

  it("compares values regardless of key order", () => {
    expect(canonical({ b: 1, a: [{ d: 2, c: 3 }] })).toBe(canonical({ a: [{ c: 3, d: 2 }], b: 1 }));
    expect(canonical({ a: 1, b: undefined })).toBe(canonical({ a: 1 }));
  });
});

describe("mergeDocuments (design section 6.4)", () => {
  it("covers the cases the design names", () => {
    expect(mergeFixtures.map(([f]) => f).sort()).toEqual(
      expect.arrayContaining([
        "merge-different-rules.json",
        "merge-edit-delete.json",
        "merge-named-order.json",
        "merge-params-both.json",
        "merge-regime-added.json",
        "merge-regime-both.json",
        "merge-regime-removed.json",
        "merge-reorder-both.json",
        "merge-same-rule.json",
      ]),
    );
  });

  it.each(mergeFixtures)("%s gives the Spec reference result", (_file, fixture) => {
    const result = mergeDocuments(fixture.base, fixture.mine, fixture.theirs);
    expect(result.conflicts.map((c) => c.key)).toEqual(fixture.expected.conflicts);
    expect(result.document).toEqual(fixture.expected.document);
  });

  it("keeps a param, a def and a rule named order, with each side's edit (#1511)", () => {
    const f = read<MergeFixture>(join(FIXTURES, "merge-named-order.json"));
    const { document, conflicts } = mergeDocuments(f.base, f.mine, f.theirs);
    expect(conflicts).toEqual([]);
    expect(document.params.order).toEqual({ type: "number", value: 95, min: 50, max: 99 }); // mine: 90 → 95
    expect(document.defs.order).toMatchObject({ type: "gt" }); // theirs: gte → gt
    expect(document.alpha.rules.map((r) => [r.id, r.label])).toEqual([
      ["a1", "Long while rated high enough and above the 200-day average"],
      ["order", "Mine: long above the order parameter"],
    ]);
  });

  it("sees a regime edit as the regime item (ADR 0033)", () => {
    const f = read<MergeFixture>(join(FIXTURES, "merge-regime-both.json"));
    expect(changedItems(f.base, f.mine)).toEqual(new Set(["regime"]));
    const removed = read<MergeFixture>(join(FIXTURES, "merge-regime-removed.json"));
    expect(changedItems(removed.base, removed.theirs)).toEqual(new Set(["regime"]));
  });

  it("keeps unchanged documents unchanged", () => {
    const doc = read<V3Document>(join(EXAMPLES, "liquid-rs-leaders.json"));
    const result = mergeDocuments(doc, doc, doc);
    expect(result.conflicts).toEqual([]);
    expect(result.document).toEqual(doc);
  });
});

describe("resolveConflicts", () => {
  const fixture = (name: string) => mergeFixtures.find(([f]) => f === `merge-${name}.json`)![1];

  it("Keep mine replaces their value with mine", () => {
    const f = fixture("same-rule");
    const result = mergeDocuments(f.base, f.mine, f.theirs);
    const resolved = resolveConflicts(result, f.mine, { "alpha.rule.a1": "mine" });
    expect(items(resolved)["alpha.rule.a1"]).toEqual(items(f.mine)["alpha.rule.a1"]);
    expect(changedItems(f.mine, resolved)).toEqual(new Set());
  });

  it("Take theirs keeps the merge result", () => {
    const f = fixture("same-rule");
    const result = mergeDocuments(f.base, f.mine, f.theirs);
    expect(resolveConflicts(result, f.mine, { "alpha.rule.a1": "theirs" })).toEqual(result.document);
  });

  it("Keep mine on an edit against their delete restores the rule in my position", () => {
    const f = fixture("edit-delete");
    const result = mergeDocuments(f.base, f.mine, f.theirs);
    const [conflict] = result.conflicts;
    const resolved = resolveConflicts(result, f.mine, { [conflict!.key]: "mine" });
    const resolvedItems = items(resolved);
    expect(resolvedItems[conflict!.key]).toEqual(items(f.mine)[conflict!.key]);
    expect(resolvedItems["portfolio.order"]).toEqual(items(f.mine)["portfolio.order"]);
  });
});

describe("reconcileRemote (design section 6.3)", () => {
  const fixture = (name: string) => mergeFixtures.find(([f]) => f === `merge-${name}.json`)![1];

  it("takes theirs when there are no local edits", () => {
    const f = fixture("different-rules");
    const out = reconcileRemote(f.base, f.base, f.theirs);
    expect(out.doc).toEqual(f.theirs);
    expect(out.base).toEqual(f.theirs);
    expect(out.conflicts).toEqual([]);
    expect(out.changed).toEqual(changedItems(f.base, f.theirs));
  });

  it("merges local edits so only mine stay dirty", () => {
    const f = fixture("different-rules");
    const out = reconcileRemote(f.base, f.mine, f.theirs);
    expect(out.conflicts).toEqual([]);
    expect(out.base).toEqual(f.theirs);
    expect(changedItems(out.base, out.doc)).toEqual(changedItems(f.base, f.mine));
  });

  it("reports conflicts and keeps mine for Keep mine", () => {
    const f = fixture("same-rule");
    const out = reconcileRemote(f.base, f.mine, f.theirs);
    expect(out.conflicts.map((c) => c.key)).toEqual(["alpha.rule.a1"]);
    expect(out.mine).toEqual(f.mine);
  });
});
