import { chartHeight } from "./layout";
import { linePath, plotScale } from "./TrendPanel";

test.each([
  ["a tablet", false, 768, 0, 340],
  ["a small laptop", false, 1024, 0, 436],
  ["a short window", false, 500, 0, 320],
  ["the wide form with a taller column beside it", true, 700, 505, 440],
  ["the wide form with a shorter column beside it", true, 800, 300, 400],
  ["a tall window", true, 1400, 505, 480],
])("chart height on %s", (_name, wide, windowHeight, besideHeight, height) => {
  expect(chartHeight({ wide, windowHeight, besideHeight })).toBe(height);
});

test("the trend scale takes in zero, with losses below it", () => {
  // The plot is 128 px high with 18 px free at each end, so 92 px spans the values.
  const profit = plotScale([5, 10, null]);
  expect([profit(10), profit(5), profit(0)]).toEqual([18, 64, 110]);
  const loss = plotScale([-1, 3]);
  expect([loss(3), loss(0), loss(-1)]).toEqual([18, 87, 110]);
});

test("an unknown quarter breaks its margin line", () => {
  expect(linePath([1, 2, null, 4], (index) => index * 10, (value) => value)).toBe("M0 1L10 2M30 4");
});
