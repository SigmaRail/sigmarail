import { describe, expect, it } from "vitest";
import { EMPTY_RUN_COSTS, parseRunCosts } from "./runCosts";

describe("parseRunCosts", () => {
  it("requires every field", () => {
    expect(parseRunCosts(EMPTY_RUN_COSTS)).toEqual({ error: expect.stringContaining("use 0 for none") });
  });

  it("accepts stated zero costs", () => {
    expect(parseRunCosts({ commission_per_share: "0", commission_minimum: "0", slippage_bps: "0" })).toEqual({
      costs: { commission_per_share: 0, commission_minimum: 0, slippage_bps: 0 },
    });
  });

  it("parses stated costs", () => {
    expect(parseRunCosts({ commission_per_share: "0.005", commission_minimum: "1", slippage_bps: "5" })).toEqual({
      costs: { commission_per_share: 0.005, commission_minimum: 1, slippage_bps: 5 },
    });
  });

  it("rejects negative and out-of-range values", () => {
    expect(parseRunCosts({ commission_per_share: "-1", commission_minimum: "1", slippage_bps: "5" })).toEqual({
      error: expect.stringContaining("between 0 and 1"),
    });
    expect(parseRunCosts({ commission_per_share: "0", commission_minimum: "1", slippage_bps: "5000" })).toEqual({
      error: expect.stringContaining("between 0 and 1000"),
    });
  });
});
