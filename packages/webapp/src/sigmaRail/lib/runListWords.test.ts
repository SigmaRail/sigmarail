import type { BacktestRunSummary } from "../types";
import { byRunTime, isLiveRun, runHeadline, runMeasures, runRevision, runsAlike, runStatusWord, runProgressFraction, runProgressLine, runStrategyName, runTime, runTimeLabel, runTiming } from "./runListWords";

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
    // A version reads by its save time; with none on record, it says so (#1035).
    expect(runRevision(r)).toBe("version (save time not on record)");
    expect(runRevision({ ...r, ir_content_saved_at: new Date(2026, 11, 9, 18, 5).toISOString() })).toBe("version saved 9 Dec 2026, 18:05");
    expect(runStrategyName(run({ ir_id: "ir-1" }))).toBe("ir-1");
    expect(runStrategyName(run({}))).toBe("Strategy not recorded");
    expect(runRevision(run({}))).toBeNull();
  });

  it("gives a finished run's result as its three measures, each its own item, missing ones null, not zero (#1003)", () => {
    expect(runMeasures(run({ status: "done", total_return: 0.1234, sharpe_ratio: 1.2, max_drawdown: -0.08 }))).toEqual([
      { key: "total_return", value: 0.1234 },
      { key: "sharpe_ratio", value: 1.2 },
      { key: "max_drawdown", value: -0.08 },
    ]);
    expect(runMeasures(run({ status: "done", total_return: -0.05 }))).toEqual([
      { key: "total_return", value: -0.05 },
      { key: "sharpe_ratio", value: null },
      { key: "max_drawdown", value: null },
    ]);
    // A finished run has no sentence: its measures are its headline.
    expect(runHeadline(run({ status: "done", total_return: 0.1 }))).toBeNull();
    // A run that isn't finished has no measures.
    expect(runMeasures(run({ status: "running" }))).toBeNull();
    expect(runMeasures(run({ status: "failed" }))).toBeNull();
  });

  it("says what queued, running and failed runs are doing", () => {
    expect(runHeadline(run({ status: "pending" }))).toBe("Queued");
    expect(runHeadline(run({ status: "running", progress_pct: 0.456 }))).toBe("Simulating: 46% done");
    expect(runHeadline(run({ status: "running" }))).toBe("Running");
    expect(runHeadline(run({ status: "failed", error_message: "lean exited rc=1" }))).not.toMatch(/rc=1|lean exited/);
    expect(runHeadline(run({ status: "cancelled", error_message: "Cancelled by user" }))).toBe("This run was cancelled.");
    expect(runHeadline(run({ status: "cancelled", error_message: null }))).toBe("This run was cancelled.");
  });

  it("treats only queued and running runs as live", () => {
    expect(["pending", "running", "done", "failed"].map((status) => isLiveRun({ status }))).toEqual([true, true, false, false]);
  });
});

describe("run times in one form and order (#596)", () => {
  it("reads the job's zoned ISO time and the results' plain time as the same UTC instant", () => {
    expect(runTime("2026-12-07T21:19:05+00:00")?.toISOString()).toBe("2026-12-07T21:19:05.000Z");
    expect(runTime("2026-12-07 21:19:05")?.toISOString()).toBe("2026-12-07T21:19:05.000Z");
    expect(runTimeLabel("2026-12-07T21:19:05+00:00")).toBe(runTimeLabel("2026-12-07 21:19:05"));
    // One form for a date with a time everywhere (#1003): "7 Dec 2026, 21:19".
    expect(runTimeLabel("2026-12-07 21:19:05")).toMatch(/^\d{1,2} Dec 2026, \d{2}:\d{2}$/);
    expect(runTime(null)).toBeNull();
    expect(runTimeLabel("not a time")).toBeNull();
  });

  it("lists a finished run at 21:19 above a failed one at 17:04, with live runs first", () => {
    const failed = run({ run_id: "failed", status: "failed", run_timestamp: "2026-12-07T17:04:20+00:00" });
    const done = run({ run_id: "done", status: "done", run_timestamp: "2026-12-07 21:19:05" });
    const live = run({ run_id: "live", status: "running", run_timestamp: "2026-12-01T00:00:00+00:00" });
    const unknown = run({ run_id: "unknown", status: "done", run_timestamp: null });
    expect(byRunTime([failed, unknown, done, live]).map((r) => r.run_id)).toEqual(["live", "done", "failed", "unknown"]);
  });
});

describe("a run's timing in the Spec's words (#842)", () => {
  it("gives the served title, else the stored value, else nothing", () => {
    expect(runTiming({ decide: "at_close", title: "Trade at the close" })).toBe("Trade at the close");
    expect(runTiming({ decide: "before_open", minutes: 30, title: "Trade at the open" })).toBe("Trade at the open");
    expect(runTiming({ decide: "at_noon", title: null })).toBe("at_noon");
    expect(runTiming(null)).toBeNull();
    expect(runTiming(undefined)).toBeNull();
  });
});

describe("where an unfinished run is, in plain words (#861)", () => {
  it("names the served phase, and the session while it simulates", () => {
    expect(runProgressLine({ status: "pending", phase: { code: "waiting", title: "Waiting for its turn" } })).toBe("Waiting for its turn");
    expect(runProgressLine({ status: "running", phase: { code: "preparing", title: "Preparing data" } })).toBe("Preparing data");
    expect(
      runProgressLine({
        status: "running",
        phase: { code: "simulating", title: "Simulating" },
        sessions: { done: 70, total: 252, date: "2026-03-14" },
      }),
    ).toBe("Simulating 2026-03-14, session 70 of 252");
    expect(runHeadline(run({ status: "running", phase: { code: "reporting", title: "Building the report" } }))).toBe("Building the report");
  });

  it("moves the bar by sessions while simulating, and not in other phases", () => {
    expect(runProgressFraction({ phase: { code: "simulating" }, sessions: { done: 63, total: 252 } })).toBe(0.25);
    expect(runProgressFraction({ phase: { code: "preparing" }, progress_pct: 0.4 })).toBeNull();
    expect(runProgressFraction({ status: "running", progress_pct: 0 })).toBeNull();
    expect(runProgressFraction({ status: "running", progress_pct: 0.5 })).toBe(0.5);
  });
});

describe("rows only an id tells apart (#1004)", () => {
  it("marks the runs that match another on strategy, period, timing and time run", () => {
    const base = { spec_title: "Breakout", period_start: "2025-12-04", period_end: "2026-12-04", run_timestamp: "2026-12-10 21:19:05" };
    const runs = [
      run({ ...base, run_id: "a" }),
      run({ ...base, run_id: "b" }),
      run({ ...base, run_id: "c", period_start: "2026-09-01" }),
      run({ ...base, run_id: "d", run_timestamp: "2026-12-11 08:00:00" }),
    ];
    expect([...runsAlike(runs)].sort()).toEqual(["a", "b"]);
  });
});
