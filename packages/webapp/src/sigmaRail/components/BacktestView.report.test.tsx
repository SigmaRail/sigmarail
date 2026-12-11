import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { fetchBacktestJob, fetchBacktestReport, fetchBacktestRuns } from "../api/backtests";
import { fetchStrategyEvidence } from "../api/evidence";
import { ApiError } from "../api/httpErrors";
import { fetchPromotionGate } from "../api/live";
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
jest.mock("../api/live");
jest.mock("../api/evidence");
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
  (fetchPromotionGate as jest.Mock).mockResolvedValue({ ok: true });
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

describe("a phone opens a run's report first (#870)", () => {
  it("shows the run, its name and result first; the list is one tap away", async () => {
    (fetchBacktestReport as jest.Mock).mockResolvedValue(REPORT);
    renderRun("done");
    expect(await screen.findByTestId("report-strategy-name")).toHaveTextContent("RS");
    // Below the wide layout the list and filters are hidden while a run is open.
    expect(screen.getByTestId("runs-list-pane").className).toMatch(/(^|\s)hidden(\s|$)/);
    expect(screen.getByTestId("run-pane").className).not.toMatch(/(^|\s)hidden(\s|$)/);
    fireEvent.click(screen.getByRole("button", { name: "← All runs" }));
    expect(screen.getByTestId("runs-list-pane").className).not.toMatch(/(^|\s)hidden(\s|$)/);
    expect(screen.getByTestId("run-pane").className).toMatch(/(^|\s)hidden(\s|$)/);
    // Choosing a run brings its report back.
    fireEvent.click(screen.getAllByTestId("run-list-item")[0]!);
    expect(screen.getByTestId("run-pane").className).not.toMatch(/(^|\s)hidden(\s|$)/);
  });
});

it("keeps the list in front on a phone when the bare runs page opens the newest run by itself (#870)", async () => {
  (fetchBacktestRuns as jest.Mock).mockReset().mockResolvedValue([{ run_id: "run-1", ir_id: "ir-1", spec_title: "RS", status: "done" }]);
  (fetchBacktestReport as jest.Mock).mockResolvedValue(REPORT);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={["/en/backtests"]}>
        <BacktestView activeTab={"runs" as never} onTabChange={jest.fn()} savedScreens={[]} savedScreenId={null} liveSpec={null} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await screen.findByTestId("report-strategy-name");
  expect(screen.getByTestId("runs-list-pane").className).not.toMatch(/(^|\s)hidden(\s|$)/);
  expect(screen.getByRole("button", { name: "New backtest" })).toBeTruthy();
});

describe("the run page's way to paper (#923)", () => {
  function renderWithPromote(onTabChange: jest.Mock) {
    (fetchBacktestRuns as jest.Mock).mockReset().mockResolvedValue([{ run_id: "run-1", ir_id: "ir-1", spec_title: "RS", status: "done" }]);
    (fetchBacktestReport as jest.Mock).mockResolvedValue(REPORT);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={["/en/backtests/run-1/overview"]}>
          <BacktestView activeTab={"runs" as never} onTabChange={onTabChange} savedScreens={[]} savedScreenId={null} liveSpec={null} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }

  it("says paper isn't available yet, with the gate's reason, and promises no promotion", async () => {
    (fetchPromotionGate as jest.Mock).mockResolvedValue({ ok: false, code: "risk_sign_off_missing" });
    renderWithPromote(jest.fn());
    // The run's way to paper is the stage bar's Paper chip and Next line, said once (#929 review 2).
    // The same chip word as Deploy's for the same run (#949 point 1).
    await waitFor(() => expect(screen.getByTestId("stage-paper-state")).toHaveTextContent("Not approved"));
    // Next says the step, not the refusal again (#929 review).
    expect(screen.getByTestId("stage-next")).toHaveTextContent("Next: Risk signs off this version's limits, then run it again.");
    expect(screen.queryByRole("button", { name: "Deploy to paper" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Promote to paper/ })).toBeNull();
  });

  it("names every missing step, as Deploy does, once the run's records are read (#949 point 1)", async () => {
    (fetchPromotionGate as jest.Mock).mockResolvedValue({ ok: false, code: "risk_sign_off_missing" });
    (fetchBacktestJob as jest.Mock).mockResolvedValue({ strategy_content_hash: "h1", evidence: { status: "exploratory", sign_off_id: null } });
    (fetchStrategyEvidence as jest.Mock).mockResolvedValue({ versions: [], sign_offs: [], decisions: [] });
    renderWithPromote(jest.fn());
    await waitFor(() =>
      expect(screen.getByTestId("stage-next")).toHaveTextContent(
        "Next: Risk signs off this version's limits and the Validator accepts this version; then run it again.",
      ),
    );
    expect(screen.getByTestId("stage-paper-state")).toHaveTextContent("Not approved");
    (fetchBacktestJob as jest.Mock).mockReset().mockImplementation(() => new Promise(() => undefined));
  });

  it("promises nothing while the gate is checked, and says a failed check couldn't check (#923 review)", async () => {
    (fetchPromotionGate as jest.Mock).mockImplementation(() => new Promise(() => undefined));
    renderWithPromote(jest.fn());
    await waitFor(() => expect(screen.getByTestId("stage-paper-state")).toHaveTextContent("Checking…"));
    expect(screen.queryByRole("button", { name: "Deploy to paper" })).toBeNull();
  });

  it("sign-off records that couldn't be read (not_promoted) say Studio couldn't check (#904)", async () => {
    (fetchPromotionGate as jest.Mock).mockResolvedValue({ ok: false, code: "not_promoted" });
    renderWithPromote(jest.fn());
    await waitFor(() => expect(screen.getByTestId("stage-next")).toHaveTextContent("Studio couldn't check"));
  });

  it("a failed gate check says Studio couldn't check, with Deploy to look again", async () => {
    (fetchPromotionGate as jest.Mock).mockRejectedValue(new ApiError("Unauthorized", 401, null));
    renderWithPromote(jest.fn());
    await waitFor(() => expect(screen.getByTestId("stage-next")).toHaveTextContent("Studio couldn't check whether this run can go to paper just now."));
    expect(screen.getByRole("button", { name: "Open in Deploy" })).toBeTruthy();
  });

  it("offers Deploy to paper once the gate passes the run", async () => {
    (fetchPromotionGate as jest.Mock).mockResolvedValue({ ok: true });
    const onTabChange = jest.fn();
    renderWithPromote(onTabChange);
    fireEvent.click(await screen.findByRole("button", { name: "Deploy to paper" }));
    expect(onTabChange).toHaveBeenCalledWith("deploy");
  });
});
