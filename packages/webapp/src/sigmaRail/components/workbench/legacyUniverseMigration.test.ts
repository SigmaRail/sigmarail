import { migrateLegacyUniverseToCanonical } from "./legacyUniverseMigration";
import type { PipelineDocument } from "../strategy/StrategyDocument";
import { describeScreenerFilters } from "./ScreenerFilterSummary";

describe("legacy Universe migration", () => {
  it("copies a saved screener expression into a canonical typed query and leaves other slots empty", () => {
    const legacy = {
      strategy_name: "SPY Buy and Hold — ClickHouse Universe",
      stages: [],
      universe: {
        source: "screener",
        screen: [{ op: "eq", left: "ticker", right: "SPY" }],
        select: ["ticker", "close", "closeadj", "atr_14_pct"],
        limit_per_day: 1,
      },
    } as unknown as PipelineDocument;

    const result = migrateLegacyUniverseToCanonical(legacy, "legacy-universe-spy");
    expect(result?.document.universe_query).toMatchObject({
      version: 1,
      from: "screener",
      select: ["ticker", "close", "closeadj", "atr_14_pct"],
      where: {
        type: "eq",
        left: { type: "col", name: "ticker" },
        right: { type: "lit", value: "SPY" },
      },
      order_by: [],
      limit_per_day: 1,
    });
    expect(describeScreenerFilters(result?.document.universe_query?.where, [])).toBe('ticker = “SPY”');
    expect(result?.document.slots.universe.rules).toEqual([{
      id: "legacy-universe-spy",
      label: "Include screener results",
      priority: 0,
      once: false,
      once_scope: null,
      when: { type: "bool", value: true },
      then: [{ type: "include_candidate" }],
    }]);
    expect(result?.document.slots.alpha.rules).toEqual([]);
    expect(result?.document.slots.portfolio.rules).toEqual([]);
    expect(result?.document.slots.risk).toEqual({ rules: [], mode: null });
    expect(result?.document.slots.execution.rules).toEqual([]);
    expect(result?.report).toHaveLength(3);
    expect(result?.report.join(" ")).not.toContain("ticker ascending");
  });

  it("refuses to guess when the legacy screener filter or explicit row cap is missing", () => {
    const noFilter = { strategy_name: "No filter", stages: [], universe: { source: "screener", select: ["ticker"], limit_per_day: 1 } } as unknown as PipelineDocument;
    const noLimit = { strategy_name: "No limit", stages: [], universe: { source: "screener", screen: [{ op: "eq", left: "ticker", right: "SPY" }], select: ["ticker"] } } as unknown as PipelineDocument;

    expect(migrateLegacyUniverseToCanonical(noFilter, "rule-1")).toBeNull();
    expect(migrateLegacyUniverseToCanonical(noLimit, "rule-2")).toBeNull();
  });
});
