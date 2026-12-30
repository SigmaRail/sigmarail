import type { BacktestJobListItem } from "../types";
import { runIdOf, runningAndWaiting, startOfDay, timeLeftWords } from "./backtestRows";
import { columnsThatFit, roomAt } from "./columnsByWidth";
import { BACKTEST_DROPS } from "./BacktestsPart";
import { NAME_NARROW, NAME_ROOM, STRATEGY_DROPS } from "./DeployedStrategies";

const job = (job_id: string, status: string, more: Partial<BacktestJobListItem> = {}) => ({ job_id, status, ...more }) as BacktestJobListItem;

describe("the Dashboard's backtest rows (issue 1654)", () => {
  it("lists the running jobs, then the waiting ones by how long each has waited, and no other", () => {
    const jobs = [
      job("w2", "pending", { submitted_at: "2026-12-29T11:00:00Z" }),
      job("done", "done"),
      job("r1", "running", { submitted_at: "2026-12-29T12:00:00Z" }),
      job("w-untimed", "pending", { submitted_at: null }),
      job("w1", "pending", { submitted_at: "2026-12-29T09:30:00Z" }),
      job("failed", "failed"),
      job("cancelled", "cancelled"),
    ];
    expect(runningAndWaiting(jobs).map((j) => j.job_id)).toEqual(["r1", "w1", "w2", "w-untimed"]);
  });

  it("says the time left to the minute, never less than one, and Unknown when there is no estimate", () => {
    expect(timeLeftWords(230)).toBe("about 4 min"); // 3.83 minutes
    expect(timeLeftWords(90)).toBe("about 2 min"); // 1.5 rounds up
    expect(timeLeftWords(89)).toBe("about 1 min");
    expect(timeLeftWords(5)).toBe("about 1 min");
    expect(timeLeftWords(3600)).toBe("about 60 min");
    expect(timeLeftWords(null)).toBe("Unknown");
    expect(timeLeftWords(undefined)).toBe("Unknown");
    expect(timeLeftWords(0)).toBe("Unknown");
  });

  it("counts what finished today from the start of the viewer's day", () => {
    expect(startOfDay(new Date(2026, 11, 29, 15, 42, 7, 250))).toEqual(new Date(2026, 11, 29, 0, 0, 0, 0));
    expect(startOfDay(new Date(2026, 11, 29, 0, 0, 0, 0))).toEqual(new Date(2026, 11, 29, 0, 0, 0, 0));
  });

  it("opens the run a job made, or the job itself while it has none", () => {
    expect(runIdOf(job("j1", "running", { run_id: "r9" }))).toBe("r9");
    expect(runIdOf(job("j1", "pending"))).toBe("j1");
    expect(runIdOf(job("j1", "pending", { run_id: "" }))).toBe("j1");
  });
});

describe("the columns a Dashboard table shows at its width (issue 1654)", () => {
  const ids = (list: string[], width: number | null, drops: typeof STRATEGY_DROPS) => columnsThatFit(list.map((id) => ({ id })), width, drops).map((c) => c.id);
  const STRATEGY = ["strategy", "started", "cash", "last", "positions", "alerts"];
  const BACKTEST = ["strategy", "status", "progress", "period", "started", "left"];

  it("keeps every column until the table is measured, and at a wide table", () => {
    expect(ids(STRATEGY, null, STRATEGY_DROPS)).toEqual(STRATEGY);
    expect(ids(STRATEGY, 900, STRATEGY_DROPS)).toEqual(STRATEGY);
    expect(ids(BACKTEST, 1200, BACKTEST_DROPS)).toEqual(BACKTEST);
  });

  it("the deployed strategies lose when it started, then the starting cash, then the positions", () => {
    expect(ids(STRATEGY, 899, STRATEGY_DROPS)).toEqual(["strategy", "cash", "last", "positions", "alerts"]);
    expect(ids(STRATEGY, 759, STRATEGY_DROPS)).toEqual(["strategy", "last", "positions", "alerts"]);
    // A phone: 390 wide, less the page's padding.
    expect(ids(STRATEGY, 366, STRATEGY_DROPS)).toEqual(["strategy", "last", "alerts"]);
  });

  it("the backtests lose when it started, then the period; a phone keeps the strategy and the progress", () => {
    expect(ids(BACKTEST, 899, BACKTEST_DROPS)).toEqual(["strategy", "status", "progress", "period", "left"]);
    expect(ids(BACKTEST, 759, BACKTEST_DROPS)).toEqual(["strategy", "status", "progress", "left"]);
    expect(ids(BACKTEST, 366, BACKTEST_DROPS)).toEqual(["strategy", "progress"]);
  });

  it("gives the strategy's name a fixed column to wrap in while the table is narrow, and the free width from 1100 pixels", () => {
    const fixed = "w-36 min-w-0 font-sans sm:w-64";
    const free = "min-w-64 font-sans";
    expect(roomAt(null, NAME_ROOM, NAME_NARROW)).toBe(fixed);
    expect(roomAt(900, NAME_ROOM, NAME_NARROW)).toBe(fixed);
    expect(roomAt(1099, NAME_ROOM, NAME_NARROW)).toBe(fixed);
    expect(roomAt(1100, NAME_ROOM, NAME_NARROW)).toBe(free);
    expect(roomAt(1440, NAME_ROOM, NAME_NARROW)).toBe(free);
    // The widest room reached wins, whatever order they are listed in.
    const rooms = [{ from: 600, className: "b" }, { from: 1000, className: "c" }];
    expect([500, 600, 999, 1000].map((width) => roomAt(width, rooms, "a"))).toEqual(["a", "b", "b", "c"]);
  });
});
