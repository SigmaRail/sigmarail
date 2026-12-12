import type { BacktestRunSummary, MultiRunCompareRunItem } from "../types";
import { comparability, compareDifferences, compareRunLabel } from "./compareWords";
import { formatMeasure } from "./measures";

const run = (id: string, start: string, end: string, equity = 100_000): MultiRunCompareRunItem => ({
  run_id: id,
  period_start: start,
  period_end: end,
  run_timestamp: "2026-12-09 23:58:00",
  metrics: { start_equity: equity },
  points: [],
  point_count: 0,
});
const summary = (id: string, title: string, hash: string, decide: string, label: string): BacktestRunSummary => ({
  run_id: id,
  spec_title: title,
  ir_content_hash: hash,
  schedule: { decide, title: label },
});

describe("comparing runs (#868)", () => {
  const a = run("a", "2025-12-04", "2026-12-04");
  const b = run("b", "2025-01-02", "2025-06-30");
  const sa = summary("a", "My edit", "aaaaaaaa1111", "at_close", "Trade at the close");
  const sb = summary("b", "check-816", "bbbbbbbb2222", "at_close", "Trade at the close");

  it("labels a run by strategy name, run date and timing", () => {
    const label = compareRunLabel(a, sa);
    expect(label.name).toBe("My edit");
    expect(label.timing).toBe("Trade at the close");
    expect(label.date).toMatch(/^\d{1,2} Dec 2026, \d{2}:\d{2}$/);
  });

  it("ranks no winner when periods or capital differ, and says why", () => {
    expect(comparability([a, b])).toEqual({ comparable: false, reasons: ["they cover different periods"] });
    expect(comparability([a, run("c", "2025-12-04", "2026-12-04", 50_000)]).reasons).toEqual(["they start with different capital"]);
    expect(comparability([a, run("d", "2025-12-04", "2026-12-04")]).comparable).toBe(true);
  });

  it("lists only what differs", () => {
    const rows = compareDifferences([a, b], { a: sa, b: sb });
    expect(rows.map((r) => r.label)).toEqual(["Strategy", "Version", "Period"]);
    expect(rows[1]!.values).toEqual(["aaaaaaaa (save time not on record)", "bbbbbbbb (save time not on record)"]);
  });

  it("has no stray signs: drawdown is a size, win rate has none (#1003's rules)", () => {
    expect(formatMeasure("max_drawdown", 0.179)).toBe("17.9%");
    expect(formatMeasure("max_drawdown", -0.179)).toBe("17.9%");
    expect(formatMeasure("win_rate", 0.4)).toBe("40%");
    expect(formatMeasure("total_return", -0.031)).toBe("−3.1%");
    expect(formatMeasure("total_return", 0.12)).toBe("+12.0%");
  });
});
