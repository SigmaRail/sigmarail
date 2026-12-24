import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { fetchBacktestReport, fetchRunEquityCurve, fetchRunMonthlyReturns } from "../api/backtests";
import type { OptimizerRunPoint } from "../types";
import { OptimizerRunInspector } from "./OptimizerRunInspector";

jest.mock("../api/backtests", () => ({
  fetchBacktestReport: jest.fn(),
  fetchRunEquityCurve: jest.fn(),
  fetchRunMonthlyReturns: jest.fn(),
}));

const RUN = {
  run_id: "run-1", ir_id: "strategy-1", total_return: 0.1, annual_return: 0.1, sharpe_ratio: 1, sortino_ratio: 1,
  max_drawdown: -0.1, win_rate: 0.5, profit_factor: 1.5, total_orders: 10, score: 1, parameters: {},
};

function renderInspector(points_note: string | null, run: Partial<OptimizerRunPoint> = {}, removed: object = {}) {
  jest.mocked(fetchBacktestReport).mockResolvedValue({} as never);
  jest.mocked(fetchRunMonthlyReturns).mockResolvedValue({} as never);
  jest.mocked(fetchRunEquityCurve).mockResolvedValue({
    run_id: "run-1",
    points_note,
    points: [
      { t: 1788220800, equity: 100000 },
      { t: 1788307200, equity: 110000 },
    ],
  } as never);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <OptimizerRunInspector runPoint={{ ...RUN, ...run }} {...removed} />
    </QueryClientProvider>,
  );
}

describe("the optimizer's equity curve (#1394)", () => {
  it("shows the served summary note, and nothing without one", async () => {
    const note =
      "This chart uses equity from a backtest's summary. Those points can be up to about a week apart, so a short rise or fall may not show.";
    const { unmount } = renderInspector(note);
    expect(await screen.findByTestId("points-note")).toHaveTextContent(note);
    unmount();
    renderInspector(null);
    await screen.findByRole("img", { name: "Strategy equity curve" });
    expect(screen.queryByTestId("points-note")).toBeNull();
  });
});

describe("the optimizer's run panel shows only calculated figures (#1459)", () => {
  const TILES = ["Sharpe", "Return", "Max Drawdown", "Win Rate", "Sortino", "Profit Factor", "Orders"];

  it.each([null, undefined])("a run whose stability score is %s has the other seven tiles and no Stability tile", (stability_score) => {
    const { container } = renderInspector(null, { stability_score });
    for (const tile of TILES) expect(screen.getByText(tile)).toBeInTheDocument();
    expect(container).not.toHaveTextContent(/stability|🛡️|⚠️/i);
  });

  it("a calculated 0% keeps its tile", () => {
    renderInspector(null, { stability_score: 0 });
    expect(screen.getByText("Stability").parentElement!.textContent).toBe("Stability0% ⚠️");
  });

  it("the equity heading is the same for every run, and nothing is said about out-of-sample", () => {
    // What a sweep saved with out-of-sample days used to be given.
    const { container } = renderInspector(null, { oos_sharpe_ratio: 0.88, oos_efficiency: 0.88 } as object, { oosDays: 60 });
    expect(screen.getByText("Cumulative Equity Curve").textContent!.trim()).toBe("Cumulative Equity Curve");
    expect(container).not.toHaveTextContent(/OOS|Efficiency/);
  });
});
