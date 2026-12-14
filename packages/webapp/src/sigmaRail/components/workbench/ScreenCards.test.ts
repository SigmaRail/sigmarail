import type { V3Authoring, V3Query } from "../strategyV3/v3Document";
import { cardFields, resultsViewOf } from "./ScreenCards";

const AUTHORING = {
  fields: [
    { ns: "row", name: "close", title: "Close price" },
    { ns: "row", name: "rs_rating", title: "Relative strength rating" },
  ],
} as unknown as V3Authoring;

describe("what a card reads (#1142, #1197)", () => {
  it("names the list view in an empty slot's hint", () => {
    const query = { from: "screener", fields: { ticker: { type: "ref", ns: "row", field: "ticker" } } } as unknown as V3Query;
    expect(cardFields(query, AUTHORING)).toEqual({
      priceField: null,
      ratingField: null,
      absent: {
        price: "Add the Close price column in the list view to show it here.",
        rating: "Add the Relative strength rating column in the list view to show it here.",
      },
    });
  });

  it("reads the query's own names for the price and rating fields", () => {
    const query = {
      from: "screener",
      fields: { px: { type: "ref", ns: "row", field: "close" }, rs: { type: "ref", ns: "row", field: "rs_rating" } },
    } as unknown as V3Query;
    expect(cardFields(query, AUTHORING)).toEqual({ priceField: "px", ratingField: "rs", absent: { price: null, rating: null } });
  });

  it("is the list unless the address says grid", () => {
    expect([resultsViewOf("grid"), resultsViewOf("list"), resultsViewOf(null), resultsViewOf("cards")]).toEqual(["grid", "list", "list", "list"]);
  });
});
