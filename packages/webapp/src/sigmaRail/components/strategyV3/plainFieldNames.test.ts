import { rowFieldsIn, withPlainFieldNames } from "./plainFieldNames";

describe("the query's sentence reads row fields by their plain names (#831)", () => {
  const titles = new Map([
    ["adv20_dollar", "Average daily dollar volume, 20 sessions (USD)"],
    ["rs_rating", "Relative strength rating (percentile 0-100)"],
  ]);

  it("finds the row fields an expression references, and no other namespace", () => {
    const where = {
      type: "all",
      items: [
        { type: "ge", left: { type: "ref", ns: "row", field: "adv20_dollar" }, right: { type: "lit", value: 1 } },
        { type: "ge", left: { type: "ref", ns: "row", field: "rs_rating" }, right: { type: "ref", ns: "param", field: "min_rs" } },
      ],
    };
    expect([...rowFieldsIn(where)].sort()).toEqual(["adv20_dollar", "rs_rating"]);
  });

  it("replaces only referenced fields, as whole words, and never inside a quoted value", () => {
    const fields = new Set(["adv20_dollar", "rs_rating"]);
    expect(withPlainFieldNames('adv20_dollar is at least 5 and rs_rating_x equals "rs_rating"', fields, titles)).toBe(
      'Average daily dollar volume, 20 sessions (USD) is at least 5 and rs_rating_x equals "rs_rating"',
    );
    // A field the expression doesn't reference, or one with no served title, stays as stored.
    expect(withPlainFieldNames("rs_rating and perf_5d", new Set(["perf_5d"]), titles)).toBe("rs_rating and perf_5d");
  });
});
