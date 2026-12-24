import { fireEvent, render, screen } from "@testing-library/react";
import type { OptimizerRunPoint } from "../types";
import { OptimizerRunsTable } from "./OptimizerRunsTable";

const POINT: OptimizerRunPoint = {
  run_id: "7bbffb95-1111-2222-3333-444455556666",
  ir_id: "strat-a",
  total_return: -0.0312,
  annual_return: -0.02,
  sharpe_ratio: -0.392,
  sortino_ratio: -0.5,
  max_drawdown: -0.1571,
  win_rate: 0.4,
  profit_factor: 0.8,
  total_orders: 12,
  score: 1,
  parameters: {},
  stability_score: 0.82,
};

describe("the Optimize runs table writes figures by the shared rule (#1003 step 7)", () => {
  it("signs a return, gives a drawdown as a size, and uses a true minus; no run id in the row", () => {
    render(<OptimizerRunsTable points={[POINT]} />);
    const row = screen.getAllByRole("row")[1]!;
    expect(row).toHaveTextContent("−0.39");
    expect(row).toHaveTextContent("−3.1%");
    expect(row).toHaveTextContent("15.7%");
    expect(row).not.toHaveTextContent("−15.7%");
    expect(row).toHaveTextContent("82%");
    expect(row).not.toHaveTextContent("7bbffb95-1111");
    expect(screen.getByRole("checkbox", { name: "Select backtest 7bbffb95" })).toBeInTheDocument();
  });
});

describe("the Optimize runs table's Stability column (#1459)", () => {
  const run = (name: string, stability_score: number | null, sharpe_ratio = 1): OptimizerRunPoint => ({
    ...POINT, run_id: name, parameters: { name }, stability_score, sharpe_ratio,
  });
  const order = () =>
    screen.getAllByRole("row").slice(1).map((row) => row.querySelectorAll("td")[2]!.textContent!.replace("name=", ""));
  const header = (name: RegExp) => screen.getByRole("columnheader", { name });

  it("a run without a score reads Not available in plain text, and a calculated 0 reads 0%", () => {
    render(<OptimizerRunsTable points={[run("none", null), run("zero", 0)]} />);
    const missing = screen.getByText("Not available");
    expect(missing).toHaveClass("text-ink-muted", { exact: true });
    expect(screen.getByText("0%")).toHaveClass("text-amber-400");
  });

  it("sorting by Stability keeps runs without a score last in both directions", () => {
    render(<OptimizerRunsTable points={[run("none1", null), run("low", 0), run("none2", null), run("high", 0.9)]} />);
    fireEvent.click(header(/^Stability/));
    expect(order()).toEqual(["high", "low", "none1", "none2"]);
    fireEvent.click(header(/^Stability/));
    expect(order()).toEqual(["low", "high", "none1", "none2"]);
  });

  it("has no Stability column when no run has a score, and a sort by it returns to Sharpe", () => {
    const { rerender } = render(<OptimizerRunsTable points={[run("a", 0.9, 1), run("b", 0.1, 2)]} />);
    fireEvent.click(header(/^Stability/));
    expect(order()).toEqual(["a", "b"]);
    rerender(<OptimizerRunsTable points={[run("a", null, 1), run("b", null, 2)]} />);
    expect(screen.queryByText(/Stability|Not available/)).toBeNull();
    expect(header(/^Sharpe/)).toHaveTextContent("Sharpe ▼");
    expect(order()).toEqual(["b", "a"]);
    expect(screen.getAllByRole("columnheader")).toHaveLength(7);
    expect(screen.getAllByRole("row")[1]!.querySelectorAll("td")).toHaveLength(7);
  });
});
