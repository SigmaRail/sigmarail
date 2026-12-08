import { costsDraft, firstProblemTab, lastRunSettings, strategyRunNote } from "./strategyRun";

describe("lastRunSettings (#436)", () => {
  it("reads a job's dates, per-share costs and starting cash", () => {
    expect(
      lastRunSettings({
        run_id: "run-1",
        start_date: "2025-01-02",
        end_date: "2025-12-31",
        cost_assumptions: { commission_per_share: 0.005, commission_minimum: 1, slippage_bps: 5 },
        evaluation: { "initial-cash": "50000", benchmark: "SPY", "run-costs": "{}" },
      }),
    ).toEqual({
      runId: "run-1",
      start_date: "2025-01-02",
      end_date: "2025-12-31",
      costs: { commission_per_share: 0.005, commission_minimum: 1, slippage_bps: 5 },
      extraEnv: { "initial-cash": "50000", benchmark: "SPY" },
    });
  });

  it("keeps the dates but not costs that aren't the three per-share fields", () => {
    const settings = lastRunSettings({
      job_id: "job-2",
      start_date: "2025-01-02T00:00:00",
      end_date: "2025-06-30",
      cost_assumptions: { schema_version: 2, fees: { type: "lit", value: 0 } },
    });
    expect(settings).toMatchObject({ runId: "job-2", start_date: "2025-01-02", end_date: "2025-06-30", costs: null });
  });

  it("is null without both dates", () => {
    expect(lastRunSettings({ start_date: "2025-01-02" })).toBeNull();
    expect(lastRunSettings(null)).toBeNull();
  });

  it("turns costs into the dialog's fields", () => {
    expect(costsDraft({ commission_per_share: 0.005, commission_minimum: 1, slippage_bps: 0 })).toEqual({
      commission_per_share: "0.005",
      commission_minimum: "1",
      slippage_bps: "0",
    });
  });
});

describe("firstProblemTab (#436)", () => {
  it("opens the first slot, in editor order, that has a problem", () => {
    expect(firstProblemTab([{ path: "risk.rules[id=r1]" }, { path: "alpha.rules[0]" }])).toBe("alpha");
    expect(firstProblemTab([{ path: "universe.query" }])).toBe("universe");
    expect(firstProblemTab([{ path: "params.lookback" }])).toBe("settings");
    expect(firstProblemTab([])).toBeNull();
  });
});

describe("strategyRunNote", () => {
  it("marks legacy strategies only", () => {
    expect(strategyRunNote({ schema_status: "legacy" })).toBe("legacy");
    expect(strategyRunNote({ schema_status: "v3" })).toBeNull();
  });
});
