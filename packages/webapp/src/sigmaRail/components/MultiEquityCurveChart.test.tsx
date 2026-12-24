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

  it("says once where the points come from when any run's come from LEAN's chart (#1394)", () => {
    const note = "These points come from LEAN's equity chart. On a long run, one point can cover more than one day.";
    const run = (id: string, points_note: string | null) => ({
      run_id: id,
      metrics: { total_return: 0.1 },
      points: [
        { t: 1767312000, normalized: 100 },
        { t: 1782777600, normalized: 110 },
      ],
      points_note,
    });
    const { rerender } = render(<MultiEquityCurveChart runs={[run("a", null), run("b", note), run("c", note)] as never} />);
    expect(screen.getAllByText(note)).toHaveLength(1);
    rerender(<MultiEquityCurveChart runs={[run("a", null)] as never} />);
    expect(screen.queryByTestId("points-note")).toBeNull();
  });
});
