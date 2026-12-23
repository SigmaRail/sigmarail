import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";

import { fetchBacktestRuns } from "../api/backtests";
import { ApiError } from "../api/httpErrors";
import { BacktestView } from "./BacktestView";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en${path.startsWith("/") ? "" : "/"}${path}` }));
jest.mock("../api/backtests", () => {
  const actual = jest.requireActual("../api/backtests");
  const mocked: Record<string, unknown> = {};
  for (const k of Object.keys(actual)) {
    mocked[k] = typeof actual[k] === "function" ? jest.fn(() => new Promise(() => undefined)) : actual[k];
  }
  return mocked;
});

const RUNS = [{ run_id: "82f40e7a-0000", ir_id: "ir-2", spec_title: "Other", status: "done" }];

let path = "";
function Where() {
  path = useLocation().pathname;
  return null;
}

beforeEach(() => {
  window.matchMedia = jest.fn().mockImplementation(() => ({
    matches: true,
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
  })) as unknown as typeof window.matchMedia;
  (fetchBacktestRuns as jest.Mock).mockReset();
});

function renderList(entry = "/en/backtests") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[entry]}>
        <Routes>
          <Route path="*" element={<><Where /><BacktestView activeTab={"runs" as never} onTabChange={jest.fn()} savedScreens={[]} savedScreenId={null} liveSpec={null} /></>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Backtests list in the shared states (#1000 step 4)", () => {
  it("says it is loading your backtest runs, once, before the list answers", async () => {
    (fetchBacktestRuns as jest.Mock).mockReturnValue(new Promise(() => undefined));
    renderList();
    expect(await screen.findByTestId("runs-list-state")).toHaveTextContent(/^Loading your backtest runs…$/);
    expect(screen.getAllByText(/Loading/)).toHaveLength(1);
    expect(screen.queryByText(/0 \/ 0 runs/)).toBeNull();
  });

  it("a failed list says Couldn't load with Try again, and the run pane adds nothing", async () => {
    (fetchBacktestRuns as jest.Mock)
      .mockRejectedValueOnce(new ApiError("Gateway Timeout", 504, null))
      .mockResolvedValueOnce(RUNS);
    renderList();
    await screen.findByText(/^Couldn't load your backtest runs\./);
    const failed = screen.getByTestId("runs-list-state");
    expect(failed).toHaveTextContent(/^Couldn't load your backtest runs\. The server took too long to answer\.Try again$/);
    expect(screen.queryByText(/Run details are unavailable/)).toBeNull();
    fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Other")).toBeInTheDocument();
  });

  it("with no runs at all, says so and offers to open Strategies", async () => {
    (fetchBacktestRuns as jest.Mock).mockResolvedValue([]);
    renderList();
    await screen.findByText(/^No backtests yet\./);
    const empty = screen.getByTestId("runs-list-state");
    expect(empty).toHaveTextContent(/^No backtests yet\. Run one from a strategy\.Open Strategies$/);
    fireEvent.click(within(empty).getByRole("button", { name: "Open Strategies" }));
    expect(path).toBe("/en/strategies");
  });

  it("with runs that the filters hide, offers to reset the filters", async () => {
    (fetchBacktestRuns as jest.Mock).mockResolvedValue(RUNS);
    renderList();
    expect(await screen.findByText("Other")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Only runs that placed orders" }));
    const empty = await screen.findByTestId("runs-list-state");
    expect(empty).toHaveTextContent(/^No runs match these filters\.Reset the filters$/);
    fireEvent.click(within(empty).getByRole("button", { name: "Reset the filters" }));
    expect(await screen.findByText("Other")).toBeInTheDocument();
  });

  it("a search the server answers with no runs says none match, not that there are no backtests", async () => {
    (fetchBacktestRuns as jest.Mock).mockImplementation(async (opts: { search?: string }) => (opts?.search ? [] : RUNS));
    renderList();
    expect(await screen.findByText("Other")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Search runs"), { target: { value: "zzzz" } });
    await screen.findByText(/^No runs match these filters\./, {}, { timeout: 3000 });
    expect(screen.queryByText(/No backtests yet/)).toBeNull();
    // The open run is hidden by the search: its pane still says so (#596).
    expect(screen.getByTestId("run-hidden")).toHaveTextContent(/The open run isn.t in the list/);
  });

  it("on a phone with a run's address, the run pane says the runs are loading, never a blank page", async () => {
    (fetchBacktestRuns as jest.Mock).mockReturnValue(new Promise(() => undefined));
    renderList("/en/backtests/82f40e7a-0000/overview");
    // The list is hidden below the wide layout while a run is open, so the run pane carries the state
    // there; on the wide layout the list beside it does (designer on 43b06544).
    const pane = await screen.findByTestId("run-pane");
    const state = await within(pane).findByTestId("run-pane-state");
    expect(state).toHaveTextContent(/^Loading your backtest runs…$/);
    expect(state.parentElement!.className).toMatch(/(^|\s)lg:hidden(\s|$)/);
  });
});

