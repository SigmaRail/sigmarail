import { dateSpans } from "./dailyMovingAverages";

test("a long range is cut into spans the data query returns whole, with no day missed or repeated (#1088)", () => {
  // 2020-01-01 + 1299 days (2020 is a leap year) = 2023-07-23.
  expect(dateSpans("2020-01-01", "2023-12-31")).toEqual([
    ["2020-01-01", "2023-07-23"],
    ["2023-07-24", "2023-12-31"],
  ]);
  expect(dateSpans("2025-11-02", "2026-12-09")).toEqual([["2025-11-02", "2026-12-09"]]);
  expect(dateSpans("2026-12-09", "2026-12-09")).toEqual([["2026-12-09", "2026-12-09"]]);
});
