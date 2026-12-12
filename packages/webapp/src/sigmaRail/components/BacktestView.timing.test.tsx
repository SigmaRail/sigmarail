import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { fetchBacktestReport, fetchBacktestRuns } from "../api/backtests";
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

const RUNS = [
  {
    run_id: "run-close-1",
    ir_id: "ir-1",
    spec_title: "At the close",
    status: "done",
    schedule: { decide: "at_close", title: "Trade at the close" },
  },
  { run_id: "run-old-2", ir_id: "ir-2", spec_title: "Older run", status: "done" },
];

beforeEach(() => {
  window.matchMedia = jest.fn().mockImplementation(() => ({
    matches: true,
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
  })) as unknown as typeof window.matchMedia;
  (fetchBacktestRuns as jest.Mock).mockReset().mockResolvedValue(RUNS);
  (fetchBacktestReport as jest.Mock)
    .mockReset()
    .mockResolvedValue({ run_id: "run-close-1", ir_id: "ir-1", period: { start: "2024-01-02", end: "2024-12-31" } });
});

function renderRun(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <BacktestView activeTab={"runs" as never} onTabChange={jest.fn()} savedScreens={[]} savedScreenId={null} liveSpec={null} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const rowFor = async (name: string) =>
  (await screen.findAllByTestId("run-list-item")).find((row) => within(row).queryByText(name))!;

describe("run pages show the run's timing (#842)", () => {
  it("shows the served title on the run's row, and nothing on a run with no schedule", async () => {
    renderRun("/en/backtests/run-close-1/overview");
    expect(within(await rowFor("At the close")).getByTestId("run-timing")).toHaveTextContent("Trade at the close");
    expect(within(await rowFor("Older run")).queryByTestId("run-timing")).toBeNull();
    // Each row carries its run id for tests to find, since the id is no longer in its text (#1004).
    expect(await rowFor("At the close")).toHaveAttribute("data-run-id", "run-close-1");
  });

  it("shows the timing on the run page, next to its period", async () => {
    renderRun("/en/backtests/run-close-1/overview");
    const timing = await screen.findByTestId("report-timing");
    expect(timing).toHaveTextContent("Timing: Trade at the close");
  });
});

describe("a stopped run's log button (#1004 step 6, designer)", () => {
  it("is named for the log, not an error, on a cancelled run", async () => {
    (fetchBacktestRuns as jest.Mock).mockResolvedValue([
      ...RUNS,
      { run_id: "run-stopped-3", ir_id: "ir-3", spec_title: "Stopped run", status: "cancelled" },
    ]);
    renderRun("/en/backtests/run-close-1/overview");
    const row = await rowFor("Stopped run");
    expect(within(row).getByRole("button", { name: "View log" })).toHaveTextContent("Log");
    expect(within(row).queryByRole("button", { name: /error/i })).toBeNull();
  });
});
