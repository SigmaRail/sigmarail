import {
  MAX_UNIVERSE_FIELDS,
  canUndoAdd,
  chosenField,
  fieldCatalog,
  isUndone,
  readAt,
  readsUniverse,
  returnField,
  undoAdd,
  universeReaders,
} from "./universeFields";
import { listFields } from "../ruleFieldPicker/fieldSearch";
import { type V3Authoring, type V3Document, type V3Expr, blankV3Document } from "./v3Document";

const row = (field: string): V3Expr => ({ type: "ref", ns: "row", field });
const lit = (value: unknown): V3Expr => ({ type: "lit", value });
const above = (left: V3Expr, right: V3Expr): V3Expr => ({ type: "gt", left, right });

const authoring = {
  nodes: [
    { type: "gt", returns: "bool", fields: [], group: "comparison" },
    { type: "div", returns: "number", fields: [], group: "arithmetic" },
    { type: "lag", returns: "number", fields: [], group: "history" },
  ],
  namespaces: [
    { ns: "row", title: "Row" },
    { ns: "param", title: "Parameter" },
    { ns: "def", title: "Definition" },
    { ns: "pos", title: "Position" },
  ],
  fields: [
    { ns: "row", name: "close", type: "number", basis: "adjusted", title: "Close", meaning: "The closing price." },
    { ns: "row", name: "sma50d", type: "number", basis: "adjusted", title: "50-day moving average" },
    { ns: "row", name: "sector", type: "string", basis: "none", title: "Sector" },
    { ns: "row", name: "rs_rating", type: "number", basis: "none", title: "RS rating" },
    { ns: "row", name: "in_universe", type: "bool", basis: "none", title: "In the universe" },
    { ns: "pos", name: "stop", type: "number", basis: "adjusted", title: "Stop price" },
  ],
} as unknown as V3Authoring;

const AT = "alpha.rules[id=a1].when.items[0].left";

/** Alpha has two rules; Universe returns the close, the RS rating as `rs`, and a computed ratio. */
function strategy(): V3Document {
  const doc = blankV3Document("Leaders");
  const rule = (id: string, when: V3Expr) => ({ id, when, then: [] });
  return {
    ...doc,
    params: { floor: { type: "number", value: 10 } },
    defs: {},
    universe: {
      rules: [],
      query: {
        fields: {
          close: row("close"),
          rs: row("rs_rating"),
          ratio: { type: "div", left: row("close"), right: row("sma50d") },
        },
        where: above(row("close"), lit(5)),
        order_by: [{ expr: row("close"), direction: "desc" }],
        limit: 50,
      },
    },
    alpha: {
      ...doc.alpha,
      rules: [rule("a1", { type: "and", items: [above(row("close"), lit(1))] }), rule("a2", above(row("rs"), lit(80)))],
    },
  } as unknown as V3Document;
}
/** The rule's own edit, as its editor makes it. */
const edited = (doc: V3Document, name: string): V3Document => {
  const copy = JSON.parse(JSON.stringify(doc)) as V3Document;
  (copy.alpha.rules[0]!.when!.items as { left: V3Expr }[])[0]!.left = row(name);
  return copy;
};
const add = (doc: V3Document, name: string) =>
  returnField(edited(doc, name), { path: AT, name, before: readAt(doc, AT) as V3Expr });
const NS = ["def", "param", "pos", "row"];
const withFields = (doc: V3Document, fields: Record<string, V3Expr>): V3Document => ({
  ...doc,
  universe: { ...doc.universe, query: { ...doc.universe.query!, fields } },
});
const group = (doc: V3Document, id: string) =>
  fieldCatalog(doc, authoring, NS, true).others.find((each) => each.id === id);

describe("a definition's type, from the served types of what it reads", () => {
  const def = (field: string): V3Expr => ({ type: "ref", ns: "def", field });
  const defs: Record<string, V3Expr> = {
    stop_distance: { type: "div", left: row("close"), right: lit(20) },
    trending: above(row("close"), row("sma50d")),
    floor_again: { type: "ref", ns: "param", field: "floor" },
    held_stop: { type: "ref", ns: "pos", field: "stop" },
    member: row("in_universe"),
    // `rs` is the author's name for the stored RS rating; `ratio` is a column Universe computes.
    strength: row("rs"),
    stretch: row("ratio"),
    twice_removed: def("stop_distance"),
    loop_a: def("loop_b"),
    loop_b: def("loop_a"),
    gone: def("no_such_definition"),
    // The served result of `pick` is "any": it holds whatever it is given.
    either: { type: "pick", items: [row("close")] },
  };
  const authoringWithPick = {
    ...authoring,
    nodes: [...authoring.nodes, { type: "pick", returns: "any", fields: [], group: "logic" }],
  } as unknown as V3Authoring;
  const typed = (doc: V3Document, returned = true) =>
    Object.fromEntries(
      fieldCatalog(doc, authoringWithPick, NS, returned)
        .others.find((each) => each.id === "def")!
        .fields.map(({ name, type }) => [name, type])
    );

  it("types each definition a rule can read, and leaves the type out when the served types don't say", () => {
    expect(typed({ ...strategy(), defs })).toEqual({
      stop_distance: "number",
      trending: "bool",
      floor_again: "number",
      held_stop: "number",
      member: "bool",
      strength: "number",
      stretch: "number",
      twice_removed: "number",
      loop_a: undefined,
      loop_b: undefined,
      gone: undefined,
      either: undefined,
    });
  });

  it("reads a row field as the place does: the returned column in a rule, the stored field in the screen", () => {
    // Universe returns a yes/no column under the stored number's name.
    const doc = { ...withFields(strategy(), { sma50d: above(row("close"), row("sma50d")) }), defs: { level: row("sma50d") } };
    expect(typed(doc, true)).toEqual({ level: "bool" });
    expect(typed(doc, false)).toEqual({ level: "number" });
  });

  it("keeps a number definition out of a yes/no condition, and a yes/no one out of a number (#1360 fault A)", () => {
    const doc = { ...strategy(), defs: { stop_distance: defs.stop_distance!, trending: defs.trending!, either: defs.either! } };
    const offered = (fit: "bool" | "number") => {
      const listing = listFields(fieldCatalog(doc, authoringWithPick, NS, true), "", fit);
      return {
        definitions: listing.groups.find((each) => each.id === "def")!.fields.map((item) => item.field.name),
        leftOut: listing.leftOut,
      };
    };
    // A definition whose type isn't known stays offered: Check decides.
    expect(offered("bool")).toEqual({ definitions: ["either", "trending"], leftOut: true });
    expect(offered("number")).toEqual({ definitions: ["either", "stop_distance"], leftOut: true });
  });
});

describe("fieldCatalog", () => {
  it("lists what Universe returns, with a renamed field under the author's name", () => {
    expect(fieldCatalog(strategy(), authoring, NS, true).universe).toEqual([
      { id: "row.close", name: "close", title: "Close", type: "number", meaning: "The closing price." },
      { id: "row.rs", name: "rs", title: "rs", type: "number", meaning: undefined, storedTitle: "RS rating" },
      { id: "row.ratio", name: "ratio", title: "ratio", type: "number", computed: true },
    ]);
  });

  it("types a column of one fixed value by that value", () => {
    const doc = withFields(strategy(), { flag: lit(true), count: lit(3), name: lit("Technology") });
    expect(fieldCatalog(doc, authoring, NS, true).universe.map(({ name, type }) => [name, type])).toEqual([
      ["flag", "bool"],
      ["count", "number"],
      ["name", "string"],
    ]);
  });

  it("offers to add only stored fields Universe doesn't return under any name", () => {
    const { add, addBlock } = fieldCatalog(strategy(), authoring, NS, true);
    expect(add.map((field) => field.name)).toEqual(["sma50d", "sector"]);
    expect(addBlock).toBeUndefined();
  });

  it("lists the slot's other values under their served names", () => {
    expect(group(strategy(), "param")).toEqual({
      id: "param",
      title: "Parameter",
      fields: [{ id: "param.floor", name: "floor", title: "floor", type: "number" }],
    });
    expect(group(strategy(), "pos")!.fields.map((field) => field.title)).toEqual(["Stop price"]);
    // Membership is set by Universe's rules, so it's readable without being returned.
    expect(group(strategy(), "row")!.fields.map((field) => field.id)).toEqual(["row.in_universe"]);
  });

  it("marks a stored field whose name a different column has", () => {
    const doc = withFields(strategy(), { sma50d: { type: "div", left: row("close"), right: lit(2) } });
    const taken = fieldCatalog(doc, authoring, NS, true).add.filter((field) => field.nameTaken);
    expect(taken.map((field) => field.name)).toEqual(["sma50d"]);
  });

  it("blocks adding when Universe has no screen or returns 200 fields", () => {
    const doc = strategy();
    expect(fieldCatalog({ ...doc, universe: { ...doc.universe, query: null } }, authoring, NS, true).addBlock).toBe(
      "no-screen"
    );
    const fields = (count: number) => Object.fromEntries(Array.from({ length: count }, (_, i) => [`f${i}`, lit(i)]));
    expect(MAX_UNIVERSE_FIELDS).toBe(200);
    expect(fieldCatalog(withFields(doc, fields(199)), authoring, NS, true).addBlock).toBeUndefined();
    expect(fieldCatalog(withFields(doc, fields(200)), authoring, NS, true).addBlock).toBe("full");
  });

  it("offers every stored field, and nothing to add, inside the screen", () => {
    const catalog = fieldCatalog(strategy(), authoring, ["row"], false);
    expect(catalog.universe).toEqual([]);
    expect(catalog.add).toEqual([]);
    expect(catalog.others.map((each) => [each.title, each.fields.map((field) => field.name)])).toEqual([
      ["Fields", ["close", "sma50d", "sector", "rs_rating"]],
    ]);
  });

  it("says when the screen looks back, also through a definition", () => {
    const doc = strategy();
    const looksBack = (each: V3Document) => fieldCatalog(each, authoring, NS, true).looksBack;
    const lag = { type: "lag", value: row("close"), sessions: 5 } as V3Expr;
    expect(looksBack(doc)).toBe(false);
    expect(looksBack(withFields(doc, { before: lag }))).toBe(true);
    // A definition only the rules read doesn't count.
    expect(looksBack({ ...doc, defs: { earlier: lag } })).toBe(false);
    expect(
      looksBack({
        ...withFields(doc, { before: { type: "ref", ns: "def", field: "earlier" } }),
        defs: { earlier: lag },
      })
    ).toBe(true);
  });
});

it("titles the chosen field as the list does, and a missing one as typed", () => {
  const catalog = fieldCatalog(strategy(), authoring, NS, true);
  expect(chosenField(row("close"), catalog, authoring)).toEqual({ id: "row.close", title: "Close" });
  expect(chosenField(row("rs"), catalog, authoring)).toEqual({ id: "row.rs", title: "rs" });
  expect(chosenField(row("sma50d"), catalog, authoring)).toEqual({ id: "row.sma50d", title: "50-day moving average" });
  expect(chosenField(row("gone"), catalog, authoring)).toEqual({ id: "row.gone", title: "gone" });
  expect(chosenField(row(""), catalog, authoring)).toBeNull();
});

it("tells the screen, which reads stored fields, from the rules and definitions", () => {
  expect(readsUniverse(strategy(), "universe.query.where")).toBe(false);
  expect(readsUniverse(strategy(), "universe.rules[id=u1].when")).toBe(true);
  expect(readsUniverse(strategy(), "portfolio.allocation.order_by[0].expr")).toBe(true);
  expect(readsUniverse(strategy(), "defs.trend")).toBe(true);
  // A definition reads whatever the place that uses it reads.
  const used = {
    ...withFields(strategy(), { before: { type: "ref", ns: "def", field: "trend" } }),
    defs: { trend: row("close") },
  };
  expect(readsUniverse(used, "defs.trend")).toBe(false);
  // One the screen and a rule both use reads what the rule does, also through another definition.
  const trend = { type: "ref", ns: "def", field: "trend" };
  const rules = [{ ...used.alpha.rules[1]!, when: { type: "ref", ns: "def", field: "outer" } }];
  const both = { ...used, defs: { ...used.defs, outer: trend }, alpha: { ...used.alpha, rules } } as V3Document;
  expect(readsUniverse(both, "defs.trend")).toBe(true);
  // A screen on its own page has no Universe to return from.
  expect(readsUniverse(strategy(), "where")).toBe(false);
});

it("counts a rule or definition that reads a group's holdings as reading the group's column", () => {
  const start = strategy();
  const held = (field: string) => above({ type: "ref", ns: "grp", field }, lit(2));
  const [first, second] = start.alpha.rules;
  const doc = (groups: unknown[]) =>
    ({
      ...start,
      defs: { crowded: held("sector_weight") },
      alpha: { ...start.alpha, rules: [first!, { ...second!, when: held("sector_positions") }] },
      portfolio: { ...start.portfolio, allocation: { ...start.portfolio.allocation, groups } },
    }) as unknown as V3Document;
  expect(universeReaders(doc([{ by: "sector" }]), "sector").sort()).toEqual([
    "alpha.rules[id=a2]",
    "defs.crowded",
    "portfolio.allocation",
  ]);
  // Another column's group, and a group no limit makes, don't come from this column.
  expect(universeReaders(doc([{ by: "sector" }]), "close")).toEqual(["alpha.rules[id=a1]"]);
  expect(universeReaders(doc([]), "sector")).toEqual([]);
});

describe("adding a field and undoing it", () => {
  const pick = () => add(strategy(), "sma50d")!;

  it("changes the rule and the returned fields only", () => {
    const before = strategy();
    const { doc } = pick();
    expect(readAt(doc, AT)).toEqual(row("sma50d"));
    expect(doc.universe.query).toEqual({
      ...before.universe.query,
      fields: { ...before.universe.query!.fields, sma50d: row("sma50d") },
    });
    expect(doc.alpha.rules[1]).toEqual(before.alpha.rules[1]);
  });

  it("puts both parts back", () => {
    const { doc, added } = pick();
    const undone = undoAdd(doc, added)!;
    expect(undone).toEqual(strategy());
    expect(isUndone(undone, added)).toBe(true);
    expect(isUndone(doc, added)).toBe(false);
  });

  it("leaves a later edit elsewhere alone", () => {
    const { doc, added } = pick();
    const later = {
      ...doc,
      universe: { ...doc.universe, query: { ...doc.universe.query!, limit: { type: "lit", value: 20 } } },
    };
    expect(undoAdd(later, added)!.universe.query!.limit).toEqual({ type: "lit", value: 20 });
  });

  it("refuses once the rule's field or the added column changed", () => {
    const { doc, added } = pick();
    const rules = (list: V3Document["alpha"]["rules"]) => ({ ...doc, alpha: { ...doc.alpha, rules: list } });
    const renamed: Record<string, V3Expr> = { ...doc.universe.query!.fields, average: row("sma50d") };
    delete renamed.sma50d;
    expect(canUndoAdd(add(doc, "sector")!.doc, added)).toBe(false);
    expect(canUndoAdd(rules(doc.alpha.rules.slice(1)), added)).toBe(false);
    expect(canUndoAdd(withFields(doc, renamed), added)).toBe(false);
    expect(canUndoAdd(withFields(doc, { ...doc.universe.query!.fields, sma50d: lit(1) }), added)).toBe(false);
    expect(undoAdd(rules([]), added)).toBeNull();
    // The rule still has a place to put the old field back, but the column is now something else.
    expect(undoAdd(withFields(doc, { ...doc.universe.query!.fields, sma50d: lit(1) }), added)).toBeNull();
  });

  it("refuses once another rule, a definition or a group limit starts to read the field", () => {
    const { doc, added } = pick();
    const [first, second] = doc.alpha.rules;
    const other = {
      ...doc,
      alpha: { ...doc.alpha, rules: [first!, { ...second!, when: above(row("sma50d"), lit(1)) }] },
    };
    expect(canUndoAdd(other, added)).toBe(false);
    expect(canUndoAdd({ ...doc, defs: { trend: row("sma50d") } }, added)).toBe(false);
    const allocation = { ...doc.portfolio.allocation, groups: [{ by: "sma50d" }] };
    expect(canUndoAdd({ ...doc, portfolio: { ...doc.portfolio, allocation } } as unknown as V3Document, added)).toBe(
      false
    );
  });

  it("doesn't count a rule that already read the field before the pick", () => {
    const start = strategy();
    const already = { ...start.alpha.rules[1]!, when: above(row("sma50d"), lit(80)) };
    const { doc, added } = add(
      { ...start, alpha: { ...start.alpha, rules: [start.alpha.rules[0]!, already] } },
      "sma50d"
    )!;
    expect(canUndoAdd(doc, added)).toBe(true);
    // Where that rule reads it may move; it still read the field before the pick.
    const moved = { ...already, when: { type: "not", item: already.when } };
    expect(canUndoAdd({ ...doc, alpha: { ...doc.alpha, rules: [doc.alpha.rules[0]!, moved] } }, added)).toBe(true);
  });

  it("refuses once the same rule reads the field a second time", () => {
    const { doc, added } = pick();
    const again = JSON.parse(JSON.stringify(doc)) as V3Document;
    (again.alpha.rules[0]!.when!.items as V3Expr[]).push(above(row("sma50d"), lit(2)));
    expect(canUndoAdd(again, added)).toBe(false);
  });

  it("isn't stopped by a definition only the screen uses, which reads the stored field", () => {
    const { doc, added } = pick();
    const screened = withFields(doc, {
      ...doc.universe.query!.fields,
      before: { type: "ref", ns: "def", field: "trend" },
    });
    expect(canUndoAdd({ ...screened, defs: { trend: row("sma50d") } }, added)).toBe(true);
  });

  describe("in a definition", () => {
    const def = (field: string): V3Expr => ({ type: "ref", ns: "def", field });
    const withDefs = (defs: Record<string, V3Expr>) => ({ ...strategy(), defs });
    const secondRule = (doc: V3Document, when: V3Expr): V3Document => ({
      ...doc,
      alpha: { ...doc.alpha, rules: [doc.alpha.rules[0]!, { ...doc.alpha.rules[1]!, when }] },
    });
    /** The author picks sma50d in a definition whose field was still blank. */
    const pickInTrend = (start: V3Document) =>
      returnField(
        { ...start, defs: { ...start.defs, trend: above(row("sma50d"), lit(1)) } },
        { path: "defs.trend.left", name: "sma50d", before: row("") }
      )!;
    const blank = withDefs({ trend: above(row(""), lit(1)) });

    it("undoes while nothing new uses the definition", () => {
      const { doc, added } = pickInTrend(blank);
      expect(undoAdd(doc, added)).toEqual(blank);
      // A rule that used it before the pick is back where it was.
      const used = secondRule(blank, def("trend"));
      const later = pickInTrend(used);
      expect(undoAdd(later.doc, later.added)).toEqual(used);
    });

    it("refuses once a rule uses the definition, also through another one", () => {
      const { doc, added } = pickInTrend(blank);
      expect(undoAdd(secondRule(doc, def("trend")), added)).toBeNull();
      const outer = { ...doc, defs: { ...doc.defs, outer: def("trend") } };
      expect(undoAdd(secondRule(outer, def("outer")), added)).toBeNull();
    });

    it("refuses once the screen uses the definition", () => {
      const { doc, added } = pickInTrend(blank);
      expect(undoAdd(withFields(doc, { ...doc.universe.query!.fields, up: def("trend") }), added)).toBeNull();
    });

    it("refuses once a rule that already read the field uses the definition", () => {
      const { doc, added } = pickInTrend(secondRule(blank, above(row("sma50d"), lit(80))));
      const both = { type: "and", items: [above(row("sma50d"), lit(80)), def("trend")] };
      expect(undoAdd(secondRule(doc, both), added)).toBeNull();
    });
  });

  it("refuses once a rule uses a definition that already read the field", () => {
    const { doc, added } = add({ ...strategy(), defs: { trend: row("sma50d") } }, "sma50d")!;
    expect(canUndoAdd(doc, added)).toBe(true);
    const when = above({ type: "ref", ns: "def", field: "trend" }, lit(80));
    const rules = [doc.alpha.rules[0]!, { ...doc.alpha.rules[1]!, when }];
    expect(canUndoAdd({ ...doc, alpha: { ...doc.alpha, rules } }, added)).toBe(false);
  });

  it("never overwrites a returned column or passes 200", () => {
    const doc = strategy();
    expect(add(withFields(doc, { sma50d: lit(1) }), "sma50d")).toBeNull();
    const full = Object.fromEntries(Array.from({ length: 200 }, (_, i) => [`f${i}`, lit(i)]));
    expect(add(withFields(doc, full), "sma50d")).toBeNull();
  });

  it("doesn't guess which of two rules with one id to undo", () => {
    const doc = strategy();
    const twice = [doc.alpha.rules[0]!, { ...doc.alpha.rules[1]!, id: "a1" }];
    const { doc: after, added } = add({ ...doc, alpha: { ...doc.alpha, rules: twice } }, "sma50d")!;
    expect(after.universe.query!.fields.sma50d).toEqual(row("sma50d"));
    expect(canUndoAdd(after, added)).toBe(false);
  });
});
