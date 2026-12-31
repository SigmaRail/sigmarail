import { fireEvent, render, screen } from "@testing-library/react";
import type { OptimizerRunPoint } from "../types";
import { OptimizerScatterChart } from "./OptimizerScatterChart";

const HEATMAP = {
  param_x_name: "stop", param_x_values: [], param_y_name: null, param_y_values: [],
  sharpe_matrix: [], return_matrix: [], drawdown_matrix: [], run_id_matrix: [],
};

const run = (run_id: string, stop: number, stability_score: number | null): OptimizerRunPoint => ({
  run_id, ir_id: "s", total_return: 0.1, annual_return: 0.1, sharpe_ratio: 1.5, sortino_ratio: 1, max_drawdown: -0.05,
  win_rate: 0.5, profit_factor: 1.5, total_orders: 10, score: 1, parameters: { stop }, stability_score,
});

const chart = (points: OptimizerRunPoint[]) => (
  <OptimizerScatterChart heatmap={HEATMAP} allPoints={points} paretoFrontier={[]} />
);
const tooltips = (container: HTMLElement) => [...container.querySelectorAll("title")].map((title) => title.textContent);
const fills = (container: HTMLElement) =>
  [...container.querySelectorAll("circle")].map((circle) => circle.getAttribute("fill"));

const metric = () => screen.getByRole("combobox", { name: "Color metric" });
const openMetrics = () => fireEvent.keyDown(metric(), { key: "ArrowDown" });

describe("the sweep chart's stability score (#1459)", () => {
  const scrollIntoView = Element.prototype.scrollIntoView;
  beforeAll(() => {
    Element.prototype.scrollIntoView = () => undefined; // jsdom has none
  });
  afterAll(() => {
    Element.prototype.scrollIntoView = scrollIntoView;
  });

  it("a tooltip says when a score isn't available, and a calculated 0 reads 0%", () => {
    const { container } = render(chart([run("a", 0.1, null), run("b", 0.2, 0)]));
    expect(tooltips(container)).toEqual([
      "stop: 0.1\nSharpe: 1.50\nReturn: +10.0%\nMax drawdown: 5.0%\nStability: not available\nConstraints: met",
      "stop: 0.2\nSharpe: 1.50\nReturn: +10.0%\nMax drawdown: 5.0%\nStability: 0%\nConstraints: met",
    ]);
  });

  it("coloring by Stability outlines a run without a score and leaves it out of the color range", () => {
    // Between 0.8 and 0.9, 0.8 is the lowest (red). Counting the missing score as 0 would make it green.
    const { container } = render(chart([run("a", 0.1, null), run("b", 0.2, 0.8), run("c", 0.3, 0.9)]));
    openMetrics();
    fireEvent.keyDown(screen.getByRole("option", { name: "Stability Index" }), { key: "Enter" });
    expect(metric()).toHaveTextContent("Stability Index");
    expect(fills(container)).toEqual(["none", "#ef4444", "#10b981"]);
    expect(container.querySelector("circle")).toHaveAttribute("stroke", "#6b7280");
  });

  it("with no score in the sweep there is no tooltip line or color choice, and a chosen one returns to Sharpe", () => {
    const { container, rerender } = render(chart([run("a", 0.1, 0.5), run("b", 0.2, 0.9)]));
    openMetrics();
    fireEvent.keyDown(screen.getByRole("option", { name: "Stability Index" }), { key: "Enter" });
    rerender(chart([run("a", 0.1, null), run("b", 0.2, null)]));
    expect(metric()).toHaveTextContent("Sharpe Ratio");
    expect(tooltips(container)[0]).toBe("stop: 0.1\nSharpe: 1.50\nReturn: +10.0%\nMax drawdown: 5.0%\nConstraints: met");
    openMetrics();
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Sharpe Ratio", "Total Return", "Max Drawdown",
    ]);
  });
});
