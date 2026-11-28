import {
  migrateCompiledUniverseQueryToCanonical,
  migrateLegacyUniverseToCanonical,
} from "./legacyUniverseMigration";
import type { PipelineDocument } from "../strategy/StrategyDocument";
import { describeScreenerFilters } from "./ScreenerFilterSummary";

describe("legacy Universe migration", () => {
  it("builds a canonical draft from a compiled query when no authored pipeline can be recovered", () => {
    const query = {
      version: 2,
      spine: "screener_price_tech_daily",
      select: ["ticker", "close", "overall_score"],
      where: {
        type: "gte",
        left: { type: "col", name: "close" },
        right: { type: "lit", value: 10 },
      },
      order_by: [{ field: "overall_score", direction: "desc" }],
      limit_per_day: 100,
      computed: [{ alias: "score_copy", kind: "number", expr: { type: "col", name: "overall_score" } }],
    } as never;

    const result = migrateCompiledUniverseQueryToCanonical("Compiled strategy", "compiled-universe", query);

    expect(result?.document.universe_query).toEqual(query);
    expect(result?.document.slots.universe.rules).toMatchObject([
      { when: { type: "bool", value: true }, then: [{ type: "include_candidate" }] },
    ]);
    expect(result?.document.slots.alpha.rules).toEqual([]);
    expect(result?.document.slots.portfolio.rules).toEqual([]);
    expect(result?.document.slots.risk).toEqual({ rules: [], mode: null });
    expect(result?.document.slots.execution.rules).toEqual([]);
    expect(result?.report.join(" ")).toContain("No other compiled slot behavior was inferred");
  });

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
    expect(result?.report.join(" ")).toContain("Risk remains unconfigured");
    expect(result?.report.join(" ")).not.toContain("ticker ascending");
  });

  it("migrates explicitly authored SPY buy-and-hold settings into typed rules without inferring no-risk", () => {
    const legacy = {
      strategy_name: "SPY Buy and Hold — ClickHouse Universe",
      stages: [],
      universe: {
        source: "screener",
        screen: [{ op: "eq", left: "ticker", right: "SPY" }],
        select: ["ticker", "close", "closeadj", "atr_14_pct"],
        limit_per_day: 1,
      },
      alpha: { mode: "always_long", insight_period_days: 730 },
      sizing: {
        policy: "equal_weight",
        max_weight: 1,
        max_positions: 1,
        target_exposure: 1,
      },
      execution: { type: "market_order", fill_session: "moo" },
      documentation: {
        purpose: "Historical SPY buy-and-hold positive control.",
        assumptions: ["No active exit or risk overlay."],
      },
    } as unknown as PipelineDocument;

    const result = migrateLegacyUniverseToCanonical(legacy, "legacy-spy");

    expect(result?.document.slots.alpha.rules).toEqual([{
      id: "legacy-spy-alpha",
      label: "Emit long insight",
      priority: 0,
      once: false,
      once_scope: null,
      when: { type: "bool", value: true },
      then: [{
        type: "emit_insight",
        direction: "up",
        period_days: { type: "lit", value: 730 },
      }],
    }]);
    expect(result?.document.slots.portfolio.rules).toMatchObject([{
      id: "legacy-spy-portfolio",
      then: [{ type: "set_target", weight: { type: "lit", value: 1 } }],
    }]);
    expect(result?.document.slots.execution.rules).toMatchObject([{
      id: "legacy-spy-execution",
      then: [{ type: "market_order", session: "moo" }],
    }]);
    expect(result?.document.slots.risk).toEqual({ rules: [], mode: null });
    expect(result?.report.join(" ")).toContain("Risk remains unconfigured");
  });

  it("refuses to guess when the legacy screener filter or explicit row cap is missing", () => {
    const noFilter = { strategy_name: "No filter", stages: [], universe: { source: "screener", select: ["ticker"], limit_per_day: 1 } } as unknown as PipelineDocument;
    const noLimit = { strategy_name: "No limit", stages: [], universe: { source: "screener", screen: [{ op: "eq", left: "ticker", right: "SPY" }], select: ["ticker"] } } as unknown as PipelineDocument;

    expect(migrateLegacyUniverseToCanonical(noFilter, "rule-1")).toBeNull();
    expect(migrateLegacyUniverseToCanonical(noLimit, "rule-2")).toBeNull();
  });
});
