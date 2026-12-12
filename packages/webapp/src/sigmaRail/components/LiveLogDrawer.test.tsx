import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { LiveLogDrawer } from "./LiveLogDrawer";

// The log request is the outside world: it never answers here.
jest.mock("../api/backtests", () => ({ fetchBacktestJobLog: jest.fn(() => new Promise(() => undefined)) }));

function renderDrawer(props: Partial<Parameters<typeof LiveLogDrawer>[0]> = {}) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <LiveLogDrawer jobId="7bbffb95-1111-2222-3333-444455556666" irId="strat-mxihhgzg-t832" status="running" onClose={() => undefined} {...props} />
    </QueryClientProvider>,
  );
}

describe("the execution log names its backtest and strategy, never a cut id (#1004)", () => {
  it("titles the log plainly and puts the ids in badges", () => {
    renderDrawer({ strategyName: "Designer E2E walk 1210" });
    expect(screen.getByRole("heading", { name: "Execution log" })).toBeInTheDocument();
    expect(screen.getByTestId("id-badge-backtest")).toHaveAttribute("title", "Backtest id: 7bbffb95-1111-2222-3333-444455556666");
    expect(screen.getByTestId("id-badge-strategy")).toHaveAttribute("title", "Strategy id: strat-mxihhgzg-t832");
    expect(screen.getByText("Strategy: Designer E2E walk 1210")).toBeInTheDocument();
  });

  it("says a strategy's name wasn't recorded rather than printing its id", () => {
    renderDrawer();
    expect(screen.getByText("Strategy: name not recorded")).toBeInTheDocument();
  });
});

describe("a finished run's log window says what happened (#1004 step 6, designer)", () => {
  const { fetchBacktestJobLog } = jest.requireMock("../api/backtests") as { fetchBacktestJobLog: jest.Mock };

  it("says no log was recorded, names the status as a word, and shows no server path", async () => {
    fetchBacktestJobLog.mockResolvedValueOnce({ lines: [], log_path: "results/35a1f59d-2855-4000-8000-000000000000/lean-backtest.log" });
    renderDrawer({ status: "cancelled" });
    expect(await screen.findByText("No log was recorded for this run.")).toBeInTheDocument();
    expect(screen.queryByText(/Waiting/)).toBeNull();
    expect(screen.getByText("Cancelled")).toBeInTheDocument();
    expect(screen.queryByText(/lean-backtest\.log|results\//)).toBeNull();
  });

  it("still waits for lines while the run is live", async () => {
    fetchBacktestJobLog.mockResolvedValueOnce({ lines: [], log_path: null });
    renderDrawer({ status: "running" });
    expect(await screen.findByText("Waiting for the first log lines…")).toBeInTheDocument();
    expect(screen.getByText("Running")).toBeInTheDocument();
  });
});

describe("a log that couldn't be read is not called empty (#1040, Architect)", () => {
  const { fetchBacktestJobLog } = jest.requireMock("../api/backtests") as { fetchBacktestJobLog: jest.Mock };

  it("says the log couldn't be loaded, not that none was recorded", async () => {
    fetchBacktestJobLog.mockRejectedValueOnce(new Error("Log file is locked"));
    renderDrawer({ status: "done" });
    expect(await screen.findByText(/^The log couldn't be loaded/)).toBeInTheDocument();
    expect(screen.queryByText("No log was recorded for this run.")).toBeNull();
  });
});
