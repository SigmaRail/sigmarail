import { type FieldFit, type PickableField, type ReadyCatalog, listFields } from "./fieldSearch";

const field = (name: string, title: string, more: Partial<PickableField> = {}): PickableField => ({
  id: `row.${name}`,
  name,
  title,
  type: "number",
  ...more,
});

const CATALOG: ReadyCatalog = {
  status: "ready",
  universe: [field("rs", "rs", { storedTitle: "Relative strength rating" }), field("close", "Closing price")],
  others: [{ id: "pos", title: "Position", fields: [{ id: "pos.r", name: "r", title: "Gain in R", type: "number" }] }],
  add: [
    field("sma200d", "200-day simple moving average"),
    field("sma50d_slope", "50-day moving average change"),
    field("sma50d", "50-day simple moving average", { meaning: "Mean of recent sessions." }),
    field("trend_a", "Close distance from the average"),
    field("trend_b", "Close distance from the average"),
    field("above", "50-day average above the 150-day", { type: "bool" }),
  ],
};

/** Each group as its title, its total and the names listed, in order. */
const listed = (query: string, fit?: FieldFit, catalog = CATALOG) =>
  listFields(catalog, query, fit).groups.map((group) => [
    group.title,
    group.total,
    group.fields.map((option) => option.field.name),
  ]);

const shownNames = (query: string) =>
  listFields(CATALOG, query)
    .groups.flatMap((group) => group.fields)
    .filter((option) => option.showName)
    .map((option) => option.field.name);

describe("listFields", () => {
  it("keeps the Universe's order and sorts what can be added by title, numbers by size", () => {
    expect(listed("", "number")).toEqual([
      ["In your Universe", 2, ["rs", "close"]],
      ["Position", 1, ["r"]],
      ["Add to Universe", 5, ["sma50d_slope", "sma50d", "sma200d", "trend_a", "trend_b"]],
    ]);
  });

  it("leaves out fields of another kind and says so", () => {
    expect(listed("", "bool")).toEqual([["Add to Universe", 1, ["above"]]]);
    expect(listFields(CATALOG, "", "bool").leftOut).toBe(true);
    expect(listFields(CATALOG, "").leftOut).toBe(false);
  });

  it("with a search, says so only when a field of another kind matches it", () => {
    expect(listFields(CATALOG, "150-day", "number")).toEqual({ groups: [], leftOut: true });
    expect(listFields(CATALOG, "50-day", "number").leftOut).toBe(true);
    expect(listFields(CATALOG, "closing", "number").leftOut).toBe(false);
    expect(listFields(CATALOG, "zebra", "number")).toEqual({ groups: [], leftOut: false });
    // By its meaning, once no title or name matches.
    const add = [field("new_high", "At a high", { type: "bool", meaning: "Highest in a year." })];
    expect(listFields({ ...CATALOG, add }, "highest year", "number")).toEqual({ groups: [], leftOut: true });
  });

  it("matches every word in any order, past the hyphen", () => {
    expect(listed("average 50 day", "number")).toEqual([["Add to Universe", 5, ["sma50d_slope", "sma50d"]]]);
  });

  it("puts the exact name first, then titles where a word starts, then the rest", () => {
    expect(listed("sma50d", "number")).toEqual([["Add to Universe", 5, ["sma50d", "sma50d_slope"]]]);
    const add = [field("a", "A reclose"), field("b", "Z close"), field("close", "Zz")];
    expect(listed("close", undefined, { ...CATALOG, universe: [], others: [], add })).toEqual([
      ["Add to Universe", 3, ["close", "b", "a"]],
    ]);
  });

  it("finds a renamed column by its stored field's title", () => {
    expect(listed("relative strength")).toEqual([["In your Universe", 2, ["rs"]]]);
  });

  it("looks in meanings only when no title or name matches", () => {
    expect(listed("recent")).toEqual([["Add to Universe", 6, ["sma50d"]]]);
    const add = [field("a", "Recent high"), field("b", "Other", { meaning: "Recent sessions." })];
    expect(listed("recent", undefined, { ...CATALOG, add })).toEqual([["Add to Universe", 2, ["a"]]]);
  });

  it("shows exact names for shared titles and for matches made by name", () => {
    expect(shownNames("")).toEqual(["trend_a", "trend_b"]);
    expect(shownNames("sma200")).toEqual(["sma200d"]);
    expect(shownNames("200-day simple")).toEqual([]);
  });

  it("greys only what can't be added", () => {
    const disabled = (catalog: ReadyCatalog) =>
      listFields(catalog, "closing")
        .groups.flatMap((group) => group.fields)
        .map((option) => [option.key, option.disabled]);
    const stored = field("close", "Closing price (price)", { nameTaken: true });
    expect(disabled({ ...CATALOG, add: [stored, field("closing_range", "Closing range")] })).toEqual([
      ["universe:row.close", false],
      ["add:row.close", true],
      ["add:row.closing_range", false],
    ]);
    expect(disabled({ ...CATALOG, addBlock: "full", add: [field("closing_range", "Closing range")] })).toEqual([
      ["universe:row.close", false],
      ["add:row.closing_range", true],
    ]);
  });
});
