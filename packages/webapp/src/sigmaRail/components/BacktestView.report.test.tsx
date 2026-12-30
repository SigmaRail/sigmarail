import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { fetchBacktestReport, fetchBacktestRuns, fetchRunClosedTrades, fetchRunOrders, fetchTickerCandles } from "../api/backtests";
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
jest.mock("../api/paperDeployments", () => ({ ...jest.requireActual("../api/paperDeployments"), fetchPaperDeployments: jest.fn(async () => []) }));
// The glossary that names the measures (#1003): served with no entries, names read as words.
jest.mock("../api/glossary", () => ({ fetchGlossary: jest.fn(async () => []) }));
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
    expect((await screen.findAllByText("2 Jan 2024 → 31 Dec 2024")).length).toBeGreaterThan(0);
    // #1003: the heading writes the period as the setup line does.
    expect(screen.getByTestId("report-period")).toHaveTextContent("Period: 2 Jan 2024 → 31 Dec 2024");
    expect(screen.queryByTestId("run-report-failed")).toBeNull();
    expect(fetchBacktestReport).toHaveBeenCalledTimes(3);
  });

  it("a report that really fails says why and offers Try again", async () => {
    (fetchBacktestReport as jest.Mock)
      .mockRejectedValueOnce(new ApiError("The server ran into a problem.", 500, null))
      .mockResolvedValue(REPORT);
    renderRun("done");
    const failed = await screen.findByTestId("run-report-failed");
    expect(failed).toHaveTextContent(/^Couldn't load this run's report\. The server ran into a problem\.Try again$/);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.getAllByText("2 Jan 2024 → 31 Dec 2024").length).toBeGreaterThan(0));
  });
});

describe("a report's warnings (#1562)", () => {
  it("shows a missing code version once, under Technical details and not under Warnings", async () => {
    const commit = "Served commit sentence.";
    const data = "Served data sentence.";
    (fetchBacktestReport as jest.Mock).mockResolvedValue({
      ...REPORT,
      warnings: [commit, data],
      warning_details: [
        { code: "commit_not_recorded", message: commit, meaning: null, change: null },
        { code: "quality_unverified", message: data, meaning: null, change: null },
      ],
    });
    renderRun("done");
    const notes = await screen.findByTestId("report-developer-notes");
    expect(within(notes).getAllByRole("listitem", { hidden: true }).map((li) => li.textContent)).toEqual([commit]);
    expect(screen.getAllByText(commit)).toHaveLength(1);
    const warnings = screen.getByRole("heading", { name: "Warnings" }).closest("section")!;
    expect(within(warnings).getAllByRole("listitem").map((li) => li.textContent)).toEqual([data]);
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

  const VALIDATOR_NEXT =
    "Have someone try to prove this version's backtest wrong, then record an accept or a reject. If you work alone, that can be you. It is recorded outside Studio, through an AI assistant connected to SigmaRail MCP.";
  const COSTS_NEXT = "Run a new backtest of this version; every new run states its trading costs.";
  const refusal = {
    ok: false,
    code: "validator_accept_missing",
    message: `Not approved for paper yet: this version has no Validator review. ${VALIDATOR_NEXT}`,
    checks: [
      { area: "validator", title: "Validator review", passed: false, code: "validator_accept_missing", message: "This version has no Validator review yet.", next: VALIDATOR_NEXT, actor: "validator_review", recorded: null },
      { area: "costs", title: "Trading costs", passed: false, code: "costs_not_stated", message: "This run's trading costs haven't been stated.", next: COSTS_NEXT, actor: "you", recorded: null },
    ],
  };

  it("says paper isn't available yet, with the gate's next steps, and promises no promotion", async () => {
    (fetchPromotionGate as jest.Mock).mockResolvedValue(refusal);
    renderWithPromote(jest.fn());
    // The run's way to paper is the stage bar's Paper chip and Next line, said once (#929 review 2).
    // The same chip word as Deploy's for the same run (#949 point 1).
    await waitFor(() => expect(screen.getByTestId("stage-paper-state")).toHaveTextContent("Not approved"));
    // Next says every failing check's step, in the gate's order and words (ADR 0103 rule 3).
    expect(screen.getByTestId("stage-next")).toHaveTextContent(`Next: ${VALIDATOR_NEXT} ${COSTS_NEXT}`);
    expect(screen.queryByRole("button", { name: "Deploy to paper" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Promote to paper/ })).toBeNull();
  });

  it("without served checks, Next says the gate's sentence", async () => {
    (fetchPromotionGate as jest.Mock).mockResolvedValue({ ...refusal, checks: [] });
    renderWithPromote(jest.fn());
    await waitFor(() => expect(screen.getByTestId("stage-next")).toHaveTextContent(refusal.message));
  });

  it("promises nothing while the gate is checked, and says a failed check couldn't check (#923 review)", async () => {
    (fetchPromotionGate as jest.Mock).mockImplementation(() => new Promise(() => undefined));
    renderWithPromote(jest.fn());
    await waitFor(() => expect(screen.getByTestId("stage-paper-state")).toHaveTextContent("Checking…"));
    expect(screen.queryByRole("button", { name: "Deploy to paper" })).toBeNull();
  });

  it("approval records that couldn't be read (not_promoted) say Studio couldn't check (#904)", async () => {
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
    const deploy = await screen.findByRole("button", { name: "Deploy to paper" });
    // Beside it, the run isn't told to get what it already has (#1602).
    await waitFor(() => expect(screen.getByTestId("stage-next").textContent).toBe("Next: This run is approved for paper. A person starts it on Deploy."));
    fireEvent.click(deploy);
    expect(onTabChange).toHaveBeenCalledWith("deploy");
  });
});

describe("the run report's Highlights (#1003, designer on 02a97916)", () => {
  it("shows no Highlights heading when every served line repeats the Metrics grid", async () => {
    (fetchBacktestReport as jest.Mock).mockResolvedValue({
      ...REPORT,
      highlights: ["Total return: -2.80%", "Sharpe: -0.39", "Max drawdown: 18.50%", "Orders: 36"],
    });
    renderRun("done");
    expect((await screen.findAllByText("2 Jan 2024 → 31 Dec 2024")).length).toBeGreaterThan(0);
    expect(screen.queryByText("Highlights")).toBeNull();
    expect(screen.queryByText("Max drawdown: 18.50%")).toBeNull();
  });
});

describe("Backtests' run rows never cut off a measure (#1003 step 2)", () => {
  it("writes the run's three measures as whole items on a line that wraps", async () => {
    (fetchBacktestRuns as jest.Mock)
      .mockReset()
      .mockResolvedValue([{ run_id: "run-1", ir_id: "ir-1", spec_title: "RS", status: "done", total_return: 0.155, sharpe_ratio: 0.591, max_drawdown: -0.157 }]);
    (fetchBacktestReport as jest.Mock).mockResolvedValue(REPORT);
    const client = new QueryClient();
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/en/backtests"]}>
          <BacktestView activeTab={"runs" as never} onTabChange={jest.fn()} savedScreens={[]} savedScreenId={null} liveSpec={null} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const row = await screen.findByTestId("run-list-item");
    const measures = await within(row).findAllByTestId("run-measure");
    expect(measures.map((m) => m.textContent)).toEqual(["Total return +15.5%", "Sharpe 0.59", "Max drawdown 15.7%"]);
    expect(within(row).getByTestId("run-measures")).toHaveClass("flex-wrap");
  });

  it("writes the run's period as the report does (#1003)", async () => {
    (fetchBacktestRuns as jest.Mock)
      .mockReset()
      .mockResolvedValue([
        { run_id: "run-1", ir_id: "ir-1", spec_title: "RS", status: "done", period_start: "2026-09-01", period_end: "2026-11-30" },
        { run_id: "run-2", ir_id: "ir-1", spec_title: "RS", status: "done", period_start: "2026-09-01", period_end: null },
      ]);
    (fetchBacktestReport as jest.Mock).mockResolvedValue(REPORT);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={["/en/backtests"]}>
          <BacktestView activeTab={"runs" as never} onTabChange={jest.fn()} savedScreens={[]} savedScreenId={null} liveSpec={null} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const rows = await screen.findAllByTestId("run-list-item");
    expect(rows[0]).toHaveTextContent("1 Sep 2026 → 30 Nov 2026");
    expect(rows[1]).toHaveTextContent("1 Sep 2026");
    expect(rows[1]).not.toHaveTextContent("2026-09-01");
  });
});

describe("a run outside the list's rows still names its version by save time (#1040 review)", () => {
  it("looks the version up by strategy and hash instead of saying the save time is not on record", async () => {
    (fetchBacktestRuns as jest.Mock).mockReset().mockImplementation(async (opts: { irContentHash?: string }) =>
      opts?.irContentHash === "abc12345def"
        ? [{ run_id: "run-0", ir_id: "ir-1", ir_content_hash: "abc12345def", ir_content_saved_at: "2026-12-10T12:00:00Z", status: "done" }]
        : [{ run_id: "run-1", ir_id: "ir-1", spec_title: "RS", status: "done" }],
    );
    (fetchBacktestReport as jest.Mock).mockResolvedValue({ ...REPORT, run_id: "run-old", provenance: { ir_content_hash: "abc12345def" } });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={["/en/backtests/run-old/overview"]}>
          <BacktestView activeTab={"runs" as never} onTabChange={jest.fn()} savedScreens={[]} savedScreenId={null} liveSpec={null} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText(/version saved 10 Dec 2026/)).toBeInTheDocument();
    expect(screen.queryByText(/save time not on record/)).toBeNull();
    expect(fetchBacktestRuns).toHaveBeenCalledWith({ limit: 1, irId: "ir-1", irContentHash: "abc12345def" });
  });
});

describe("a run that didn't record its closed trades (#1486)", () => {
  const NOT_RECORDED = "Closed trades weren't recorded for this run, so their count isn't known.";
  const LOT = { id: "open_1", symbol: "BBB", direction: "Long", entry_time: "2024-03-01T00:00:00Z", exit_time: null, entry_price: 10, exit_price: null, quantity: 5, pnl: 0, pnl_pct: 0, status: "OPEN" };
  const UNKNOWN = { trades: [], open_trades: [LOT], total: null, total_reason: NOT_RECORDED, open_count: 1 };
  const NONE_CLOSED = { trades: [], open_trades: [LOT], total: 0, total_reason: null, open_count: 1 };
  function renderRunTab(tab: "overview" | "trades", closed: Record<string, unknown>) {
    (fetchBacktestRuns as jest.Mock).mockReset().mockResolvedValue([{ run_id: "run-1", ir_id: "ir-1", spec_title: "RS", status: "done" }]);
    (fetchBacktestReport as jest.Mock).mockResolvedValue(REPORT);
    (fetchRunClosedTrades as jest.Mock).mockResolvedValue({ run_id: "run-1", limit: 50, offset: 0, error: null, ...closed });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={[`/en/backtests/run-1/${tab}`]}>
          <BacktestView activeTab={"runs" as never} onTabChange={jest.fn()} savedScreens={[]} savedScreenId={null} liveSpec={null} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }
  const headerTrades = async () => {
    const verdict = await screen.findByTestId("run-verdict");
    return within(verdict).getByText("Trades").closest("[data-testid=verdict-metric]") as HTMLElement;
  };

  it("shows no count in the header, with the hover other unrecorded figures have", async () => {
    renderRunTab("overview", UNKNOWN);
    const trades = await headerTrades();
    await waitFor(() => expect(trades).toHaveTextContent(/^Tradesⓘ—$/));
    expect(within(trades).getByText("—")).toHaveAttribute("title", "Not recorded for this run");
  });

  it("says why in place of the closed-trades table, and still shows the open lots", async () => {
    renderRunTab("trades", UNKNOWN);
    expect(await screen.findByTestId("closed-trades-not-recorded")).toHaveTextContent(NOT_RECORDED);
    expect(screen.getByRole("tab", { name: /Open lots\s*1/ })).toBeInTheDocument();
  });

  it("shows Trades 0 when no trade closed", async () => {
    renderRunTab("overview", NONE_CLOSED);
    const trades = await headerTrades();
    await waitFor(() => expect(trades).toHaveTextContent(/^Tradesⓘ0$/));
  });
});

describe("the trade window opened from a report (#1593)", () => {
  afterEach(() => window.history.replaceState({}, "", "/"));

  it("carries a sold campaign's gain past its last sale, to the run's last session", async () => {
    // Bought on 6 Feb, sold on 21 Feb; the run's last session is 28 Feb and the chart runs to 1 Mar.
    const trade = { id: "closed_1", symbol: "NVDA", direction: "Long", entry_time: "2024-02-06T15:00:00Z", exit_time: "2024-02-21T15:00:00Z", entry_price: 50, exit_price: 70, quantity: 40, profit_loss: 800, return_pct: 0.4, is_win: true, status: "CLOSED" };
    const fill = (date: string, quantity: number, price: number) => ({ symbolValue: "NVDA", time: Date.parse(`${date}T15:00:00Z`) / 1000, status: "filled", direction: quantity > 0 ? "buy" : "sell", fillQuantity: quantity, fillPrice: price, quantity });
    const candles = ["2024-02-06", "2024-02-21", "2024-02-28", "2024-03-01"].map((date) => ({ date, open: 60, high: 75, low: 45, close: 60, closeunadj: 60, volume: 1000 }));
    (fetchBacktestRuns as jest.Mock).mockReset().mockResolvedValue([{ run_id: "run-1", ir_id: "ir-1", spec_title: "RS", status: "done" }]);
    (fetchBacktestReport as jest.Mock).mockResolvedValue({ ...REPORT, v3_sessions: { inline: false, first_session: "2024-01-02", last_session: "2024-02-28" } });
    (fetchRunClosedTrades as jest.Mock).mockResolvedValue({ run_id: "run-1", trades: [trade], open_trades: [], splits: {}, count: 1, open_count: 0 });
    (fetchRunOrders as jest.Mock).mockResolvedValue({ run_id: "run-1", orders: [fill("2024-02-06", 40, 50), fill("2024-02-21", -40, 70)], count: 2 });
    (fetchTickerCandles as jest.Mock).mockResolvedValue({ ticker: "NVDA", source: "daily_prices", candles });
    window.history.replaceState({}, "", "/?trade=closed_1");
    renderRun("done");
    await waitFor(() => expect(document.querySelectorAll("svg g.cursor-pointer")).toHaveLength(4));
    const hover = (i: number) => fireEvent.mouseEnter(document.querySelectorAll("svg g.cursor-pointer")[i]!);
    // 40 x (70 - 50) = $800, 40%.
    await waitFor(() => {
      hover(2);
      expect(screen.getByText("Campaign gain:").parentElement).toHaveTextContent(/^Campaign gain:\+\$800\.00\(\+40\.0%\)· no shares held$/);
    });
    hover(3);
    expect(screen.queryByText("Campaign gain:")).not.toBeInTheDocument();
  });
});
