import type { UniverseQueryV1 } from "../types";
import { screenToV3Query } from "./screenToV3Query";

const col = (name: string) => ({ type: "col", name });
const lit = (value: number) => ({ type: "lit", value });
const ref = (field: string) => ({ type: "ref", ns: "row", field });

const HIGH_RS: UniverseQueryV1 = {
  version: 1,
  from: "daily_screener",
  select: ["ticker", "rs_rating", "close", "not_a_v3_field"],
  where: { type: "all", items: [{ type: "gte", left: col("rs_rating"), right: lit(90) }, { type: "gte", left: col("close"), right: lit(5) }] },
  order_by: [{ field: "rs_rating", direction: "desc" }],
  limit_per_day: 50,
};
const KNOWN = new Set(["ticker", "rs_rating", "close", "sma50d", "sma200d"]);

describe("screenToV3Query (issue #429)", () => {
  it("keeps the screen's where, order_by and limit as the Universe query", () => {
    const result = screenToV3Query(HIGH_RS, KNOWN);
    expect(result).toEqual({
      ok: true,
      query: {
        type: "query",
        version: 3,
        from: "screener",
        fields: { ticker: ref("ticker"), rs_rating: ref("rs_rating"), close: ref("close") },
        where: {
          type: "all",
          items: [
            { type: "gte", left: ref("rs_rating"), right: { type: "lit", value: 90 } },
            { type: "gte", left: ref("close"), right: { type: "lit", value: 5 } },
          ],
        },
        // Screens breaks ties by ticker; the query says so.
        order_by: [
          { expr: ref("rs_rating"), direction: "desc" },
          { expr: ref("ticker"), direction: "asc" },
        ],
        limit: { type: "lit", value: 50 },
      },
    });
  });

  it("maps not, any, neq and arithmetic chains onto version 3 nodes", () => {
    const result = screenToV3Query(
      {
        from: "daily_screener",
        select: ["ticker"],
        where: {
          type: "any",
          items: [
            { type: "not", item: { type: "lt", left: col("close"), right: col("sma50d") } },
            { type: "neq", left: col("close"), right: lit(0) },
            {
              type: "gt",
              left: { type: "formula", op: "-", args: [col("close"), col("sma200d"), lit(1)] },
              right: { type: "formula", op: "*", args: [col("sma200d"), lit(0.1)] },
            },
          ],
        },
        order_by: [{ expr: { type: "formula", op: "/", args: [col("close"), col("sma50d")] }, direction: "asc" }],
      },
      KNOWN,
    );
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.query.where).toEqual({
      type: "any",
      items: [
        { type: "not", item: { type: "lt", left: ref("close"), right: ref("sma50d") } },
        { type: "not", item: { type: "eq", left: ref("close"), right: { type: "lit", value: 0 } } },
        {
          type: "gt",
          left: { type: "sub", left: { type: "sub", left: ref("close"), right: ref("sma200d") }, right: { type: "lit", value: 1 } },
          right: { type: "mul", left: ref("sma200d"), right: { type: "lit", value: 0.1 } },
        },
      ],
    });
    expect(result.query.order_by[0]).toEqual({ expr: { type: "div", left: ref("close"), right: ref("sma50d") }, direction: "asc" });
    expect(result.query.limit).toBeNull();
  });

  it("gives an empty screen no where", () => {
    const result = screenToV3Query({ from: "daily_screener", select: ["ticker"], where: { type: "all", items: [] } }, KNOWN);
    expect(result.ok && result.query.where).toBeNull();
  });

  it("says why a screen with a node version 3 lacks can't be used", () => {
    const result = screenToV3Query({ ...HIGH_RS, where: { type: "between", left: col("close"), low: lit(1), high: lit(2) } }, KNOWN);
    expect(result).toEqual({ ok: false, reason: "one of its filters has no version 3 form" });
  });

  it("says which fields version 3 doesn't have", () => {
    const result = screenToV3Query({ ...HIGH_RS, where: { type: "gt", left: col("legacy_score"), right: lit(1) } }, KNOWN);
    expect(result).toEqual({ ok: false, reason: "version 3 has no field named “legacy_score”" });
  });

  it("refuses an empty any group, which Screens refuses too", () => {
    const where = { type: "all", items: [{ type: "gte", left: col("close"), right: lit(5) }, { type: "any", items: [] }] };
    expect(screenToV3Query({ ...HIGH_RS, where }, KNOWN)).toEqual({
      ok: false,
      reason: "it has an empty “any” group, which Screens can't run either",
    });
  });

  it("refuses parts of a screen that change membership but have no version 3 place", () => {
    const withPostWhere = { ...HIGH_RS, post_where: { type: "gt", left: col("close"), right: lit(1) } };
    expect(screenToV3Query(withPostWhere, KNOWN)).toEqual({ ok: false, reason: "it uses a filter applied after ranking (post_where)" });
    expect(screenToV3Query({ ...HIGH_RS, computed: { ratio: {} } }, KNOWN).ok).toBe(false);
    expect(screenToV3Query({ ...HIGH_RS, post_where: null, computed: {} }, KNOWN).ok).toBe(true);
  });

  it("refuses another source and a non-integer limit", () => {
    expect(screenToV3Query({ ...HIGH_RS, from: "fundamentals" }, KNOWN).ok).toBe(false);
    expect(screenToV3Query({ ...HIGH_RS, limit_per_day: 2.5 }, KNOWN)).toEqual({
      ok: false,
      reason: "its limit “2.5” is not a whole number of stocks",
    });
  });
});
