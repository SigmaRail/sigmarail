import { madeUpLines } from "./madeUpLines";

// By hand, from the seed 7: (7 * 73 + 41) % 1009 = 552, and 2 * 552 / 1009 - 0.96 = 0.13415, so 100.13.
// The benchmark, from the seed 11: (11 * 73 + 41) % 1009 = 844, and 2 * 844 / 1009 - 0.97 = 0.70294, so 100.70.
it("starts both lines at 100 on a Monday and moves them by the written steps", () => {
  expect(madeUpLines(250).slice(0, 2)).toEqual([
    { date: "2021-01-04", strategy: 100, benchmark: 100 },
    { date: "2021-01-05", strategy: 100.13, benchmark: 100.7 },
  ]);
});

it("has one point for each weekday, so the sixth session is the next Monday", () => {
  expect(madeUpLines(6).map((point) => point.date)).toEqual([
    "2021-01-04", "2021-01-05", "2021-01-06", "2021-01-07", "2021-01-08", "2021-01-11",
  ]);
  // 1,000 weekdays are 200 whole weeks, so the last is the Friday of the 200th.
  const long = madeUpLines(1000);
  expect([long.length, long[999].date]).toEqual([1000, "2024-11-01"]);
});
