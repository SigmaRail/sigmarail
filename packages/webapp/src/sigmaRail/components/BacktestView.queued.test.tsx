import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";

import { fetchBacktestRuns, fetchRunOrders, fetchRunTradeAnalytics } from "../api/backtests";
import { BacktestView } from "./BacktestView";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
jest.mock("../api/backtests", () => {
  const actual = jest.requireActual("../api/backtests");
  const mocked: Record<string, unknown> = {};
  for (const k of Object.keys(actual)) {
    mocked[k] = typeof actual[k] === "function" ? jest.fn(() => new Promise(() => undefined)) : actual[k];
  }
  return mocked;
});
jest.mock("./BacktestRunSetupDialog", () => ({
  BacktestRunSetupDialog: ({ open, onQueued }: { open: boolean; onQueued?: (irId: string, queued: object) => void }) =>
    open ? (
      <button type="button" onClick={() => onQueued?.("ir-2", { job_id: "job-new", run_id: "job-new", status: "pending" })}>
        Queue it
      </button>
    ) : null,
}));

function Where() {
  return <output data-testid="where">{useLocation().pathname}</output>;
}

beforeEach(() => {
  window.matchMedia = jest.fn().mockImplementation(() => ({
    matches: true,
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
  })) as unknown as typeof window.matchMedia;
  (fetchBacktestRuns as jest.Mock).mockReset().mockResolvedValue([
    { run_id: "run-other", ir_id: "ir-1", spec_title: "Other", status: "done" },
  ]);
});

it("opens the run it just queued, not the run that was open (#436)", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/en/backtests/run-other/overview"]}>
        <BacktestView activeTab={"runs" as never} onTabChange={jest.fn()} savedScreens={[]} savedScreenId={null} liveSpec={null} />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: /New backtest/ }));
  fireEvent.click(screen.getByRole("button", { name: "Queue it" }));
  expect(screen.getByTestId("where")).toHaveTextContent("/en/backtests/job-new/overview");
});

it("asks for no orders or trades while the open run is queued, so none are cached as empty (#922)", async () => {
  (fetchBacktestRuns as jest.Mock).mockResolvedValue([
    { run_id: "job-new", ir_id: "ir-1", spec_title: "Queued", status: "pending" },
  ]);
  (fetchRunOrders as jest.Mock).mockClear();
  (fetchRunTradeAnalytics as jest.Mock).mockClear();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/en/backtests/job-new/overview"]}>
        <BacktestView activeTab={"runs" as never} onTabChange={jest.fn()} savedScreens={[]} savedScreenId={null} liveSpec={null} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await screen.findByRole("button", { name: /New backtest/ });
  await new Promise((resolve) => setTimeout(resolve, 0));
  expect(fetchRunOrders).not.toHaveBeenCalled();
  expect(fetchRunTradeAnalytics).not.toHaveBeenCalled();
  expect(client.getQueryCache().findAll({ predicate: (q) => q.queryKey[1] === "job-new" && q.state.dataUpdateCount > 0 })).toHaveLength(0);
});

it("forgets a run's details read before it finished, once it finishes (#922)", async () => {
  const { forgetRunDetails } = jest.requireActual("../lib/runDetailQueries");
  const client = new QueryClient();
  client.setQueryData(["backtest-orders", "job-new", 2000], { orders: [], total: 0 });
  client.setQueryData(["backtest-trade-analytics", "job-new"], null);
  client.setQueryData(["backtest-orders", "run-other", 2000], { orders: [], total: 3 });
  forgetRunDetails(client, "job-new");
  expect(client.getQueryData(["backtest-orders", "job-new", 2000])).toBeUndefined();
  expect(client.getQueryData(["backtest-trade-analytics", "job-new"])).toBeUndefined();
  expect(client.getQueryData(["backtest-orders", "run-other", 2000])).toEqual({ orders: [], total: 3 });
});
