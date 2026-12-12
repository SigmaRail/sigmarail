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
