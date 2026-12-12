import { render, screen } from "@testing-library/react";
import { growthTick, MultiEquityCurveChart } from "./MultiEquityCurveChart";

describe("the compare chart writes its numbers by the shared rule (#1003 step 7)", () => {
  it("labels a growth-of-100 tick with its change, signed, with a true minus", () => {
    expect(growthTick(90)).toBe("90 (−10%)");
    expect(growthTick(125)).toBe("125 (+25%)");
  });

  it("signs each run's return in the legend to one decimal", () => {
    const run = (id: string, total_return: number) => ({
      run_id: id,
      metrics: { total_return },
      points: [
        { t: 1767312000, normalized: 100 },
        { t: 1782777600, normalized: 100 * (1 + total_return) },
      ],
    });
    render(
      <MultiEquityCurveChart
        runs={[run("run-a", -0.028), run("run-b", 0.1077)] as never}
        labels={{ "run-a": "Strategy A", "run-b": "Strategy B" }}
      />,
    );
    expect(screen.getByText("(−2.8%)")).toBeInTheDocument();
    expect(screen.getByText("(+10.8%)")).toBeInTheDocument();
  });
});
