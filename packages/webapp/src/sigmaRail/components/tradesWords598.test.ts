import { openLotsWords } from "./ClosedTradesTable";
import { streakWords } from "./TradeAnalyticsPanel";
import { rollingCell, sparklineSegments } from "./workbench/RollingStatsMatrix";

// #598, run 4fdebd57: 86 open rows in 5 positions, streaks "63 wins · 20 loss", rolling zeros.
describe("Trades tab counts say what they count (#598)", () => {
  it("counts open rows as purchase lots in positions", () => {
    expect(openLotsWords(86, 5)).toBe("86 purchase lots still held in 5 positions; sales use the oldest shares first");
    expect(openLotsWords(1, 1)).toBe("1 purchase lot still held in 1 position; sales use the oldest shares first");
  });

  it("says streaks in words, and not recorded when LEAN recorded none", () => {
    expect(streakWords(63, "won")).toBe("63 won in a row");
    expect(streakWords(20, "lost")).toBe("20 lost in a row");
    expect(streakWords(null, "won")).toBe("won: not recorded");
  });
});

describe("Rolling statistics never show missing as a number (#598)", () => {
  it("shows a served value, else not recorded", () => {
    const row = { "1M": 1.42, "3M": "12.5%", "6M": null };
    expect(rollingCell(row, "1M")).toBe("1.42");
    expect(rollingCell(row, "3M")).toBe("12.5%");
    expect(rollingCell(row, "6M")).toBe("not recorded");
    expect(rollingCell(undefined, "1M")).toBe("not recorded");
    expect(rollingCell({ "1M": "—" }, "1M")).toBe("not recorded");
    // A real zero stays a zero, with the ratio form's two decimals (#1003 step 7).
    expect(rollingCell({ "1M": 0 }, "1M")).toBe("0.00");
  });
});

describe("The rolling trendline keeps gaps as gaps (#598 review)", () => {
  it("breaks the line where a session has no value, placed by session", () => {
    const out = sparklineSegments([null, 1, 2, null, null, 3, 4], 10, 10, 0);
    // Six sessions from the first value to the last, 2 apart; values 1..4 span the full height.
    expect(out?.segments).toEqual(["0.0,10.0 2.0,6.7", "8.0,3.3 10.0,0.0"]);
    expect(out?.count).toBe(4);
  });

  it("has no line with fewer than two values", () => {
    expect(sparklineSegments([null, 1, null])).toBeNull();
    expect(sparklineSegments([])).toBeNull();
  });
});
