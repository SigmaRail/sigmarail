import { render, screen } from "@testing-library/react";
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
