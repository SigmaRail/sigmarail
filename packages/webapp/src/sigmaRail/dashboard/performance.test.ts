import { alertsWords, performanceOf, type ValuePoint } from "./performance";

const point = (date: string, value: number, net_deposits: number | null = 0, spy_close: number | null = null): ValuePoint => ({ date, value, net_deposits, spy_close });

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

describe("performance when a session's deposits are not known (issue 1659)", () => {
  it("the latest session's return is unknown when its own deposits are, and so is the return since the start", () => {
    // 100 → 110 is +10%; the 132 after it may hold a deposit, so nothing says how much of it is a gain.
    const performance = performanceOf([point("2026-12-01", 100, 0, 50), point("2026-12-02", 110, 0, 51), point("2026-12-03", 132, null, 55)]);
    expect(performance).toEqual({ value: 132, today: null, since_start: null, spy_since_start: 55 / 50 - 1, worst_drop: null, line: [] });
  });
  it("an earlier session with unknown deposits leaves the latest session's return known", () => {
    // 110 → 121 with no deposit is +10%, whatever happened on the session before.
    const performance = performanceOf([point("2026-12-01", 100), point("2026-12-02", 110, null), point("2026-12-03", 121, 0)]);
    expect(performance.today).toBeCloseTo(0.1, 10);
    expect(performance).toMatchObject({ value: 121, since_start: null, worst_drop: null, line: [] });
  });
  it("the first session's deposits are never needed: its value is where the return starts", () => {
    const performance = performanceOf([point("2026-12-01", 100, null), point("2026-12-02", 110, 0)]);
    expect(performance.today).toBeCloseTo(0.1, 10);
    expect(performance.since_start).toBeCloseTo(0.1, 10);
  });
});

describe("performance across a value of 0 or below (issue 1659)", () => {
  it("a session that starts from a value below 0 has no return, and neither has any period that spans it", () => {
    // Borrowing: −50 → −40 would read as −20%, and −40 → 20 as −150%; neither is a return.
    const performance = performanceOf([point("2026-12-01", 100, 0, 50), point("2026-12-02", -50, 0, 51), point("2026-12-03", -40, 0, 52), point("2026-12-04", 20, 0, 53), point("2026-12-07", 30, 0, 55)]);
    expect(performance).toEqual({ value: 30, today: 0.5, since_start: null, spy_since_start: 55 / 50 - 1, worst_drop: null, line: [] });
  });
  it("the latest session is unknown when it starts from 0 or below, and the value is still the stored one", () => {
    expect(performanceOf([point("2026-12-01", 100), point("2026-12-02", 0), point("2026-12-03", 40)])).toMatchObject({ value: 40, today: null, since_start: null, line: [] });
    expect(performanceOf([point("2026-12-01", -100), point("2026-12-02", -216)])).toMatchObject({ value: -216, today: null, since_start: null, worst_drop: null, line: [] });
  });
});

describe("a deployment's alerts in its row", () => {
  it("says how many alerts the opened view lists, and how many of them need a person", () => {
    expect(alertsWords(0, 0)).toBe("None");
    expect(alertsWords(1, 0)).toBe("1, nothing to do");
    expect(alertsWords(4, 0)).toBe("4, nothing to do");
    expect(alertsWords(1, 1)).toBe("1 needs you");
    expect(alertsWords(3, 3)).toBe("3 need you");
    expect(alertsWords(3, 1)).toBe("3, 1 needs you");
    expect(alertsWords(5, 2)).toBe("5, 2 need you");
  });
});
