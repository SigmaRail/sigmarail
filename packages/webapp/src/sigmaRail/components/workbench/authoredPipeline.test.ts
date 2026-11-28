import { authoredPipelineFromLoadedSpec } from "./authoredPipeline";

describe("authoredPipelineFromLoadedSpec", () => {
  it("preserves a canonical document embedded in SigmaRail.Pipeline", () => {
    const pipeline = {
      schema_version: 2,
      expression_dialect_version: 3,
      slot_rules_version: 1,
      strategy_name: "Saved canonical strategy",
      universe_query: {
        version: 1,
        from: "screener",
        select: ["ticker", "close"],
        where: {
          type: "gt",
          left: { type: "col", name: "close" },
          right: { type: "lit", value: 100 },
        },
        order_by: [{ field: "close", direction: "desc" }],
        limit_per_day: 50,
      },
      slots: { universe: { rules: [] } },
    };

    const loaded = authoredPipelineFromLoadedSpec(undefined, {
      SigmaRail: { Pipeline: pipeline },
    });

    expect(loaded).toBe(pipeline);
    expect(loaded?.universe_query).toEqual(pipeline.universe_query);
  });

  it("prefers the dedicated authored document when both forms exist", () => {
    const authored = { slot_rules_version: 1, strategy_name: "Authored" };
    const compiledMirror = { stages: [], strategy_name: "Mirror" };

    expect(authoredPipelineFromLoadedSpec(
      { pipeline_document: authored },
      { SigmaRail: { Pipeline: compiledMirror } },
    )).toBe(authored);
  });

  it("does not treat unrelated framework data as authored pipeline", () => {
    expect(authoredPipelineFromLoadedSpec(undefined, {
      Framework: { UniverseSelection: { Parameters: { query: { version: 1 } } } },
      SigmaRail: { Pipeline: { strategy_name: "not a pipeline" } },
    })).toBeNull();
  });
});
