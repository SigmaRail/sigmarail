import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { fetchBacktestReport, fetchRunEquityCurve, fetchRunMonthlyReturns } from "../api/backtests";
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

function renderInspector(points_note: string | null) {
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
      <OptimizerRunInspector runPoint={RUN} />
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
