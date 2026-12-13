import { fieldReading, isScreenQuery, newScreenQuery, screenDocument } from "./screenDocument";
import type { V3Query } from "./v3Document";

const QUERY: V3Query = {
  type: "query",
  version: 3,
  from: "screener",
  fields: {
    ticker: { type: "ref", ns: "row", field: "ticker" },
    price: { type: "ref", ns: "row", field: "close" },
  },
  where: { type: "gte", left: { type: "ref", ns: "row", field: "rs_rating" }, right: { type: "lit", value: 80 } },
  order_by: [{ expr: { type: "ref", ns: "row", field: "rs_rating" }, direction: "desc" }],
  limit: { type: "lit", value: 50 },
};

describe("screenDocument", () => {
  it("holds the screen's query unchanged as the Universe query, with no parameters, definitions or rules", () => {
    const doc = screenDocument(QUERY);
    expect(doc.universe.query).toBe(QUERY);
    expect(doc.params).toEqual({});
    expect(doc.defs).toEqual({});
    expect(doc.universe.rules).toEqual([]);
    expect(doc.kind).toBe("sigmarail.strategy");
    expect(doc.version).toBe(3);
  });

  it("starts a new screen with a new Universe query's column and order", () => {
    expect(newScreenQuery()).toEqual({
      type: "query",
      version: 3,
      from: "screener",
      fields: { ticker: { type: "ref", ns: "row", field: "ticker" } },
      where: null,
      order_by: [{ expr: { type: "ref", ns: "row", field: "ticker" }, direction: "asc" }],
      limit: null,
    });
  });

  it("tells a version 3 query from a version 1 screen", () => {
    expect(isScreenQuery(QUERY)).toBe(true);
    expect(isScreenQuery({ version: 1, from: "daily_screener", where: {} })).toBe(false);
    expect(isScreenQuery(null)).toBe(false);
  });

  it("finds the field that reads a row field under the author's own name", () => {
    expect(fieldReading(QUERY, "close")).toBe("price");
    expect(fieldReading(QUERY, "rs_rating")).toBeNull();
  });
});
