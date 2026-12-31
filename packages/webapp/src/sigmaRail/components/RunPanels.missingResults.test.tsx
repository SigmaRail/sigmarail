import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";
import * as api from "../api/backtests";
import { ApiError } from "../api/httpErrors";
import { fetchBenchmarkPreferences } from "../api/preferences";
import { MonthlyReturnsHeatmap } from "./MonthlyReturnsHeatmap";
import { MultiEquityCurveChart } from "./MultiEquityCurveChart";
import { OptimizerRunInspector } from "./OptimizerRunInspector";
import { BenchmarkComparisonPanel } from "./workbench/BenchmarkComparisonPanel";
import { DayZeroShiftedTimelinePanel } from "./workbench/DayZeroShiftedTimelinePanel";
import { exposureTicks, PortfolioExposurePanel } from "./workbench/PortfolioExposurePanel";
import { RollingStatsMatrix } from "./workbench/RollingStatsMatrix";
import { UnderwaterDrawdownPanel } from "./workbench/UnderwaterDrawdownPanel";

// Every request a run's panels make goes over the network; nothing else is replaced.
jest.mock("../api/backtests", () => ({
  fetchBacktestReport: jest.fn(),
  fetchRunBenchmarkComparison: jest.fn(),
  fetchRunDrawdowns: jest.fn(),
  fetchRunEquityCurve: jest.fn(),
  fetchRunMonthlyReturns: jest.fn(),
  fetchRunOrders: jest.fn(),
  fetchRunPortfolioExposure: jest.fn(),
  fetchRunRollingStats: jest.fn(),
}));
jest.mock("../api/preferences", () => ({
  fetchBenchmarkPreferences: jest.fn(),
  saveBenchmarkPreferences: jest.fn(),
}));

const DOWN = new ApiError("Gateway Timeout", 504, null);
const DOWN_TEXT = "The server took too long to answer.";
const DAY = 86_400;
const T0 = 1788220800; // 2026-09-01

const answers = (name: keyof typeof api, value: unknown) => jest.mocked(api[name] as jest.Mock).mockResolvedValue(value);
const fails = (name: keyof typeof api) => jest.mocked(api[name] as jest.Mock).mockRejectedValue(DOWN);

function show(panel: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{panel}</QueryClientProvider>);
}

/** The panel's state line, once it stops loading. */
async function stateOf(testId: string, kind: "empty" | "failed") {
  await waitFor(() => expect(screen.getByTestId(testId)).toHaveAttribute("data-state", kind));
  return screen.getByTestId(testId);
}

beforeEach(() => {
  jest.resetAllMocks();
  jest.mocked(fetchBenchmarkPreferences).mockResolvedValue({ userId: "u1", preferences: [] } as never);
});

describe("portfolio exposure (#1450)", () => {
  const point = (date: string, long_pct: number, holdings_count: number | null) => ({
    date, equity: 100000, long_value: long_pct * 1000, cash_value: 100000 - long_pct * 1000,
    long_pct, cash_pct: 100 - long_pct, holdings_count,
  });

  it("a run with no recorded exposure shows its sentence and no figure", async () => {
    answers("fetchRunPortfolioExposure", { series: [], count: 0, max_holdings: null, avg_long_pct: null });
    const { container } = show(<PortfolioExposurePanel runId="r" />);
    await stateOf("exposure-state", "empty");
    expect(container).toHaveTextContent(/^Portfolio exposureDaily exposure isn't available for this run\.$/);
    expect(container.querySelector("svg")).toBeNull();
  });

  it("a failed request says so with Try again", async () => {
    fails("fetchRunPortfolioExposure");
    const { container } = show(<PortfolioExposurePanel runId="r" />);
    await stateOf("exposure-state", "failed");
    expect(container).toHaveTextContent(`Portfolio exposureCouldn't load the portfolio exposure. ${DOWN_TEXT}Try again`);
  });

  it("a recorded zero is a number, and no capacity is stated", async () => {
    answers("fetchRunPortfolioExposure", {
      series: [point("2026-09-01", 0, 0), point("2026-09-02", 0, 0)], count: 2, max_holdings: 0, avg_long_pct: 0,
    });
    const { container } = show(<PortfolioExposurePanel runId="r" />);
    expect(await screen.findByText("The share of equity in stocks and in cash after each session's close.")).toBeInTheDocument();
    expect(container).toHaveTextContent("Avg Exposure: 0%Max Holdings: 0 pos");
    expect(container).toHaveTextContent("Long: 0.0% ($0)Cash: 100.0% ($100,000)Holdings: 0");
    expect(container).not.toHaveTextContent(/capacity/i);
  });

  it("stretches the axis to a share above 100% or below 0%", () => {
    expect(exposureTicks([0, 60])).toEqual([0, 25, 50, 75, 100]);
    expect(exposureTicks([130])).toEqual([0, 25, 50, 75, 100, 125, 150]);
    expect(exposureTicks([-40, 90])).toEqual([-50, -25, 0, 25, 50, 75, 100]);
    expect(exposureTicks([380])).toEqual([0, 100, 200, 300, 400]);
  });
});

describe("monthly returns (#1450)", () => {
  const months = (extra: object) => ({ run_id: "r", years: [], matrix: {}, total_months: 0, win_months: 0, win_rate_months: null, ...extra });

  it("a run with no month shows the heading, its sentence and no profitable months", () => {
    const { container } = render(<MonthlyReturnsHeatmap data={months({})} />);
    expect(container).toHaveTextContent(/^Monthly returnsMonthly returns aren't available for this run\.$/);
  });

  it("no profitable month of three is a number", () => {
    const { container } = render(
      <MonthlyReturnsHeatmap
        data={months({ years: [2026], matrix: { "2026": { "7": 0, "8": -0.01, "9": -0.02 } }, total_months: 3, win_rate_months: 0 })}
      />,
    );
    expect(container).toHaveTextContent("Profitable months: 0 of 3 (0%)");
  });
});

describe("drawdowns (#1450)", () => {
  it("a run with no equity shows its sentence, no figure and no worst drawdowns", async () => {
    answers("fetchRunDrawdowns", { series: [], episodes: [], max_drawdown: null, current_drawdown: null, count: 0 });
    const { container } = show(<UnderwaterDrawdownPanel runId="r" />);
    await stateOf("drawdowns-state", "empty");
    expect(container).toHaveTextContent(
      /^Drawdowns and recoveriesDrawdowns can't be calculated because this run's equity history isn't available\.$/,
    );
  });

  it("a failed request says so with Try again and no figure", async () => {
    fails("fetchRunDrawdowns");
    const { container } = show(<UnderwaterDrawdownPanel runId="r" />);
    await stateOf("drawdowns-state", "failed");
    expect(container).toHaveTextContent(`Drawdowns and recoveriesCouldn't load the drawdowns. ${DOWN_TEXT}Try again`);
    expect(container).not.toHaveTextContent("%");
  });

  it("a run that never fell reads 0.0% and has no significant drawdown", async () => {
    const at = (t: number) => ({ t, date: "2026-09-01", equity: 100000, peak: 100000, drawdown_pct: 0 });
    answers("fetchRunDrawdowns", { series: [at(T0), at(T0 + DAY)], episodes: [], max_drawdown: 0, current_drawdown: 0, count: 2 });
    const { container } = show(<UnderwaterDrawdownPanel runId="r" />);
    expect(await screen.findByText("Now 0.0% below the peak")).toBeInTheDocument();
    expect(container).toHaveTextContent("Worst drawdownsNo significant drawdowns recorded.");
  });
});

describe("benchmark comparison (#1450)", () => {
  const missing = (reason: string) => ({ series: [], metrics: null, count: 0, reason, error: "equity series not available" });

  it.each([
    ["no_run_equity", "empty", "This run's equity history isn't available, so it can't be compared with SPY. If the run has just finished, its daily values may still be saving.", true],
    ["no_benchmark_prices", "empty", "This run can't be compared with SPY because there aren't enough usable SPY prices for the run's period. Choose another benchmark.", false],
    ["benchmark_read_failed", "failed", "Couldn't load the benchmark comparison.", true],
  ] as const)("%s shows its own sentence, no figures and never the server's words", async (reason, kind, text, again) => {
    answers("fetchRunBenchmarkComparison", missing(reason));
    const { container } = show(<BenchmarkComparisonPanel runId="r" />);
    const state = await stateOf("benchmark-state", kind);
    expect(state).toHaveTextContent(text);
    expect(screen.queryAllByRole("button", { name: "Try again" })).toHaveLength(again ? 1 : 0);
    expect(screen.queryByTestId("benchmark-figures")).toBeNull();
    expect(container).not.toHaveTextContent("equity series not available");
    expect(screen.getByRole("combobox", { name: "Benchmark" })).toBeEnabled();
  });

  it("a failed request says so with Try again", async () => {
    fails("fetchRunBenchmarkComparison");
    show(<BenchmarkComparisonPanel runId="r" />);
    expect(await stateOf("benchmark-state", "failed")).toHaveTextContent(
      `Couldn't load the benchmark comparison. ${DOWN_TEXT}Try again`,
    );
  });

  it.each([["no_run_equity", 2], ["no_benchmark_prices", 1], ["benchmark_read_failed", 1]] as const)(
    "after %s has been asked %i time(s) in four seconds",
    async (reason, times) => {
      jest.useFakeTimers();
      try {
        answers("fetchRunBenchmarkComparison", missing(reason));
        show(<BenchmarkComparisonPanel runId="r" />);
        await act(() => jest.advanceTimersByTimeAsync(4_000));
        expect(api.fetchRunBenchmarkComparison).toHaveBeenCalledTimes(times);
      } finally {
        jest.useRealTimers();
      }
    },
  );
});

describe("rolling statistics (#1450)", () => {
  const missing = (reason: string) => ({ metrics: {}, rolling_series: [], count: 0, reason, error: "raw server words" });

  it.each([
    ["no_run_equity", "Rolling statistics can't be calculated because this run's equity history isn't available."],
    ["no_benchmark_prices", "Rolling statistics can't be calculated because there aren't enough usable SPY prices for the run's period."],
    ["too_few_sessions", "Rolling statistics need at least 5 sessions that the run and SPY have in common. This run has fewer."],
    ["benchmark_read_failed", "Couldn't load the rolling statistics.Try again"],
  ])("%s leaves the heading and its sentence only", async (reason, text) => {
    answers("fetchRunRollingStats", missing(reason));
    const { container } = show(<RollingStatsMatrix runId="r" />);
    await stateOf("rolling-stats-state", reason === "benchmark_read_failed" ? "failed" : "empty");
    expect(container.textContent).toBe(`Rolling Statistics Matrix${text}`);
  });

  it("a failed request says so with Try again", async () => {
    fails("fetchRunRollingStats");
    show(<RollingStatsMatrix runId="r" />);
    expect(await stateOf("rolling-stats-state", "failed")).toHaveTextContent(
      `Couldn't load the rolling statistics. ${DOWN_TEXT}Try again`,
    );
  });

  it("a window of no up sessions is 0%, and a window longer than the run is not recorded", async () => {
    const row = (value: string | number) => ({ "1M": value, "3M": null, "6M": null });
    answers("fetchRunRollingStats", {
      summary_matrix: { sharpe: row(0), win_rate: row("0.0%"), volatility: row("0.0%"), beta: row(0) },
      rolling_series: [], count: 0, reason: null, error: null,
    });
    show(<RollingStatsMatrix runId="r" />);
    const cells = within((await screen.findByText("Up sessions")).closest("tr")!).getAllByRole("cell");
    expect(cells.map((cell) => cell.textContent)).toEqual(["Up sessions", "0.0%", "not recorded", "not recorded"]);
  });
});

describe("returns since the first buy (#1450)", () => {
  const BUY = { source: "order_events", orders: [{ status: "filled", direction: "buy", time: T0 }] };
  const FLAT = { points: [{ t: T0, equity: 50000 }, { t: T0 + DAY, equity: 50000 }] };

  it("a run with no equity shows its sentence, no starting amount and no horizon", async () => {
    answers("fetchRunEquityCurve", { points: [] });
    answers("fetchRunOrders", BUY);
    const { container } = show(<DayZeroShiftedTimelinePanel runId="r" totalOrders={1} />);
    expect(await stateOf("first-buy-state", "empty")).toHaveTextContent(
      /^Returns since the first buy can't be calculated because this run's equity history isn't available\.$/,
    );
    expect(screen.queryByRole("button")).toBeNull();
    expect(container).not.toHaveTextContent("$");
  });

  it.each(["fetchRunEquityCurve", "fetchRunOrders"] as const)("a failed %s request says so with Try again, and no figure", async (name) => {
    answers("fetchRunEquityCurve", FLAT);
    answers("fetchRunOrders", BUY);
    fails(name);
    const { container } = show(<DayZeroShiftedTimelinePanel runId="r" totalOrders={1} />);
    expect(await stateOf("first-buy-state", "failed")).toHaveTextContent(
      `Couldn't load the returns since the first buy. ${DOWN_TEXT}Try again`,
    );
    expect(container).not.toHaveTextContent("$");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(api[name]).toHaveBeenCalledTimes(2));
  });

  it("a flat run reads 0.0% from its own starting equity", async () => {
    answers("fetchRunEquityCurve", FLAT);
    answers("fetchRunOrders", BUY);
    const { container } = show(<DayZeroShiftedTimelinePanel runId="r" totalOrders={1} />);
    expect(await screen.findByText("Equity at first buy")).toBeInTheDocument();
    expect(container).toHaveTextContent("Equity at first buy$50,000");
    expect(container).toHaveTextContent("Return at day 10.0%");
  });
});

describe("comparing runs (#1450)", () => {
  const run = (run_id: string, total_return: number | null, points: { t: number; normalized: number }[]) =>
    ({ run_id, metrics: { total_return }, points }) as never;
  const labels = { a: "Run A", b: "Run B" };

  it("draws the run with equity and names the one without in the legend", () => {
    const { container } = render(
      <MultiEquityCurveChart
        runs={[run("a", 0.1, [{ t: T0, normalized: 100 }, { t: T0 + DAY, normalized: 110 }]), run("b", null, [])]}
        labels={labels}
      />,
    );
    expect(container.querySelectorAll("path")).toHaveLength(1);
    expect(screen.getByTitle("Run a").textContent).toBe("Run A");
    expect(screen.getByTitle("Run b").textContent).toBe("Run B · equity not available");
  });

  it("no run with equity shows the sentence and no chart", () => {
    const { container } = render(<MultiEquityCurveChart runs={[run("a", null, []), run("b", null, [])]} labels={labels} />);
    expect(container).toHaveTextContent(
      /^Equity of each run, starting at 100The equity history isn't available for these runs\.$/,
    );
    expect(container.querySelector("svg")).toBeNull();
  });
});

describe("the optimizer's selected run (#1450)", () => {
  const RUN = {
    run_id: "run-1", ir_id: "strategy-1", total_return: 0.1, annual_return: 0.1, sharpe_ratio: 1, sortino_ratio: 1,
    max_drawdown: -0.1, win_rate: 0.5, profit_factor: 1.5, total_orders: 10, score: 1, parameters: {},
  };
  const NO_MONTHS = { years: [], matrix: {}, total_months: 0, win_months: 0, win_rate_months: null };

  it.each([
    [[], "The equity history isn't available for this run."],
    [[{ t: T0, equity: 100000 }], "Only one equity value is available for this run, so there is no line to draw."],
  ])("equity %j says why there is no curve, under one monthly heading", async (points, text) => {
    answers("fetchBacktestReport", {});
    answers("fetchRunEquityCurve", { points });
    answers("fetchRunMonthlyReturns", NO_MONTHS);
    show(<OptimizerRunInspector runPoint={RUN} />);
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(await screen.findByText("Monthly returns aren't available for this run.")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Monthly returns" })).toBeNull();
    expect(screen.getByText("Monthly Returns Matrix")).toBeInTheDocument();
  });

  it("failed requests say so with Try again", async () => {
    answers("fetchBacktestReport", {});
    fails("fetchRunEquityCurve");
    fails("fetchRunMonthlyReturns");
    show(<OptimizerRunInspector runPoint={RUN} />);
    expect(await stateOf("optimizer-equity-state", "failed")).toHaveTextContent(`Couldn't load the equity curve. ${DOWN_TEXT}Try again`);
    expect(await stateOf("monthly-returns-state", "failed")).toHaveTextContent(`Couldn't load the monthly returns. ${DOWN_TEXT}Try again`);
  });
});
