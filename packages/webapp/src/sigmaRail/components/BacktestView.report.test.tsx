import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { fetchBacktestReport, fetchBacktestRuns } from "../api/backtests";
import { ApiError } from "../api/httpErrors";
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
jest.mock("./RunReportStatus", () => ({
  ...jest.requireActual("./RunReportStatus"),
  REPORT_PREPARE_RETRY_MS: 10,
}));

const SAFE = "Unable to load run/report data";
const REPORT = { run_id: "run-1", ir_id: "ir-1", period: { start: "2024-01-02", end: "2024-12-31" } };

beforeEach(() => {
  window.matchMedia = jest.fn().mockImplementation(() => ({
    matches: true,
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
  })) as unknown as typeof window.matchMedia;
  (fetchBacktestReport as jest.Mock).mockReset();
});

function renderRun(status: string) {
  (fetchBacktestRuns as jest.Mock).mockReset().mockResolvedValue([{ run_id: "run-1", ir_id: "ir-1", spec_title: "RS", status }]);
  const client = new QueryClient();
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/en/backtests/run-1/overview"]}>
        <BacktestView activeTab={"runs" as never} onTabChange={jest.fn()} savedScreens={[]} savedScreenId={null} liveSpec={null} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("the run page when a run finishes (#860)", () => {
  it("asks for no report while a run is still running or queued", async () => {
    renderRun("running");
    expect(await screen.findByTestId("run-in-progress")).toHaveTextContent("simulating this run");
    expect(fetchBacktestReport).not.toHaveBeenCalled();
  });

  it("says the report is being prepared while a finished run's results are saved, then shows it", async () => {
    (fetchBacktestReport as jest.Mock)
      .mockRejectedValueOnce(new ApiError(SAFE, 404, { detail: SAFE }))
      .mockRejectedValueOnce(new ApiError(SAFE, 404, { detail: SAFE }))
      .mockResolvedValue(REPORT);
    renderRun("done");
    expect(await screen.findByText("Run finished. Preparing the report…")).toBeTruthy();
    expect(screen.queryByText(SAFE)).toBeNull();
    expect((await screen.findAllByText("2024-01-02 → 2024-12-31")).length).toBeGreaterThan(0);
    expect(screen.queryByTestId("run-report-failed")).toBeNull();
    expect(fetchBacktestReport).toHaveBeenCalledTimes(3);
  });

  it("a report that really fails says why and offers Retry", async () => {
    (fetchBacktestReport as jest.Mock)
      .mockRejectedValueOnce(new ApiError("The server ran into a problem.", 500, null))
      .mockResolvedValue(REPORT);
    renderRun("done");
    const failed = await screen.findByTestId("run-report-failed");
    expect(failed).toHaveTextContent("The report couldn't be loaded.");
    expect(failed).toHaveTextContent("The server ran into a problem.");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.getAllByText("2024-01-02 → 2024-12-31").length).toBeGreaterThan(0));
  });
});
