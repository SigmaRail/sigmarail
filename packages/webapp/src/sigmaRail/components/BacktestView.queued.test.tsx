import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";

import { fetchBacktestRuns } from "../api/backtests";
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
