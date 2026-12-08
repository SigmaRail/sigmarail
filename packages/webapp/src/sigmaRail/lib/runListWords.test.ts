import type { BacktestRunSummary } from "../types";
import { isLiveRun, runHeadline, runRevision, runStatusWord, runStrategyName } from "./runListWords";

const run = (over: Partial<BacktestRunSummary>): BacktestRunSummary => ({ run_id: "r-1", ...over });

describe("Backtests list rows in words (#553)", () => {
  it("names every status in a word, never colour alone", () => {
    expect(["pending", "running", "done", "failed", "cancelled"].map(runStatusWord)).toEqual([
      "Queued",
      "Running",
      "Done",
      "Failed",
      "Cancelled",
    ]);
    expect(runStatusWord(null)).toBe("Status not recorded");
  });

  it("leads with the strategy and revision, falling back without inventing a name", () => {
    const r = run({ spec_title: "Breakout v2", ir_id: "ir-1", ir_content_hash: "abcdef1234567890" });
    expect(runStrategyName(r)).toBe("Breakout v2");
    expect(runRevision(r)).toBe("revision #abcdef12");
    expect(runStrategyName(run({ ir_id: "ir-1" }))).toBe("ir-1");
    expect(runStrategyName(run({}))).toBe("Strategy not recorded");
    expect(runRevision(run({}))).toBeNull();
  });

  it("gives a finished run's headline result, with missing values as not recorded, not zero", () => {
    expect(runHeadline(run({ status: "done", total_return: 0.1234, sharpe_ratio: 1.2, max_drawdown: -0.08 }))).toBe(
      "Return +12.3% · Sharpe 1.20 · worst drawdown 8.0%",
    );
    expect(runHeadline(run({ status: "done", total_return: -0.05 }))).toBe(
      "Return -5.0% · Sharpe not recorded · worst drawdown not recorded",
    );
  });

  it("says what queued, running and failed runs are doing", () => {
    expect(runHeadline(run({ status: "pending" }))).toBe("Waiting to start: what it waits for is not recorded");
    expect(runHeadline(run({ status: "running", progress_pct: 0.456 }))).toBe("Running: 46% done");
    expect(runHeadline(run({ status: "running" }))).toBe("Running: progress not recorded");
    expect(runHeadline(run({ status: "failed", error_message: "lean exited rc=1" }))).not.toMatch(/rc=1|lean exited/);
    expect(runHeadline(run({ status: "cancelled", error_message: "Cancelled by user" }))).toBe("This run was cancelled.");
    expect(runHeadline(run({ status: "cancelled", error_message: null }))).toBe("This run was cancelled.");
  });

  it("treats only queued and running runs as live", () => {
    expect(["pending", "running", "done", "failed"].map((status) => isLiveRun({ status }))).toEqual([true, true, false, false]);
  });
});
