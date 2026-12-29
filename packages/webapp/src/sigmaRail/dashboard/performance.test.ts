import { alertsNeedingWords, performanceOf, type ValuePoint } from "./performance";

const point = (date: string, value: number, net_deposits = 0, spy_close: number | null = null): ValuePoint => ({ date, value, net_deposits, spy_close });

describe("performance from a value per session", () => {
  // 100 → 110 is +10%. Then 60 is deposited and the value is 159: without the deposit 99, so −10%.
  // Then 174.9 is +10%. Chained: 1.1 × 0.9 × 1.1 = 1.089.
  const POINTS = [point("2026-12-01", 100, 0, 50), point("2026-12-02", 110, 0, 51), point("2026-12-03", 159, 60, 52), point("2026-12-04", 174.9, 0, 55)];

  it("takes deposits and withdrawals out of the return", () => {
    const performance = performanceOf(POINTS);
    expect(performance.value).toBe(174.9);
    expect(performance.today).toBeCloseTo(0.1, 10);
    expect(performance.since_start).toBeCloseTo(0.089, 10);
    expect(performance.spy_since_start).toBeCloseTo(0.1, 10);
    expect(performance.line.map((v) => Number(v.toFixed(4)))).toEqual([1, 1.1, 0.99, 1.089]);
  });
  it("the worst drop is from the highest return reached, not from the value a deposit raised", () => {
    expect(performanceOf(POINTS).worst_drop).toBeCloseTo(-0.1, 10);
    expect(performanceOf(POINTS.slice(0, 2)).worst_drop).toBe(0);
  });
  it("is unknown, never 0, without two sessions or without SPY's close", () => {
    expect(performanceOf([])).toEqual({ value: null, today: null, since_start: null, spy_since_start: null, worst_drop: null, line: [] });
    expect(performanceOf([point("2026-12-01", 100)])).toEqual({ value: 100, today: null, since_start: null, spy_since_start: null, worst_drop: null, line: [1] });
    expect(performanceOf([point("2026-12-01", 100), point("2026-12-02", 110)]).spy_since_start).toBeNull();
  });
});

describe("how many alerts need a person", () => {
  it("says the number, none, or unknown", () => {
    expect(alertsNeedingWords(null)).toBe("unknown");
    expect(alertsNeedingWords(0)).toBe("None");
    expect(alertsNeedingWords(1)).toBe("1 needs you");
    expect(alertsNeedingWords(3)).toBe("3 need you");
  });
});
