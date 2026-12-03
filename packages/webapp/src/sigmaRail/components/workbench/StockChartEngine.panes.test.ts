jest.mock("lightweight-charts", () => ({}));
import { extraPaneWeights } from "./StockChartEngine";

/** How lightweight-charts shares the chart's height: in proportion to the panes' stretch factors. */
function layout(total: number, weights: number[]): number[] {
  const sum = weights.reduce((a, b) => a + b, 0);
  return weights.map((w) => (total * w) / sum);
}

test("extra panes keep their heights however often the chart is rebuilt (#240 review)", () => {
  const base = [0.82, 0.18]; // price and volume: the base weights add up to 1, as in the engine
  let extra: Record<string, number> = { members: 0.16, "sector-mix": 0.22 };
  const first = layout(600, [...base, extra.members!, extra["sector-mix"]!]);
  for (let rebuild = 0; rebuild < 5; rebuild++) {
    const heights = layout(600, [...base, extra.members!, extra["sector-mix"]!]);
    extra = extraPaneWeights(heights, base.length, ["members", "sector-mix"]);
    const again = layout(600, [...base, extra.members!, extra["sector-mix"]!]);
    again.forEach((h, i) => expect(h).toBeCloseTo(first[i]!, 6));
  }
});

test("a resized extra pane keeps its new height", () => {
  // The user dragged the sector pane to 200px of a 600px chart.
  const heights = [280, 70, 50, 200];
  const weights = extraPaneWeights(heights, 2, ["members", "sector-mix"]);
  const rebuilt = layout(600, [280 / 350, 70 / 350, weights.members!, weights["sector-mix"]!]);
  expect(rebuilt[3]).toBeCloseTo(200, 6);
  expect(rebuilt[2]).toBeCloseTo(50, 6);
});
