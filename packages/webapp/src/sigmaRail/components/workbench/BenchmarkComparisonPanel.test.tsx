import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { Component, type ReactNode } from "react";
import { fetchRunBenchmarkComparison } from "../../api/backtests";
import { ReportPartBoundary } from "../RunReportStatus";
import { BenchmarkComparisonPanel, comparisonMetrics, unknownReasons } from "./BenchmarkComparisonPanel";

jest.mock("../../api/backtests", () => ({ fetchRunBenchmarkComparison: jest.fn() }));
jest.mock("../../api/preferences", () => ({
  fetchBenchmarkPreferences: jest.fn().mockResolvedValue({ userId: "u1", preferences: ["SMH"] }),
  saveBenchmarkPreferences: jest.fn(),
}));

const renderPanel = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <BenchmarkComparisonPanel runId="run-1" />
    </QueryClientProvider>,
  );

describe("benchmark comparison right after a run finishes (#860)", () => {
  it("says its daily values may still be saving, with Try again, instead of blanking the page", async () => {
    jest.mocked(fetchRunBenchmarkComparison).mockResolvedValue({
      series: [],
      metrics: null,
      reason: "no_run_equity",
      error: "strategy equity series not available",
    } as never);
    renderPanel();
    expect(await screen.findByText(/its daily values may still be saving\.$/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("shows figures when the benchmark's return and an answer for the strategy's were sent, and keeps a figure that is unknown as null", () => {
    expect(comparisonMetrics({})).toBeNull();
    expect(comparisonMetrics({ beta: 1 })).toBeNull();
    const sent = {
      strategy_total_return: 0.1, benchmark_total_return: 0.05, alpha: null, beta: 1, correlation: 0.8,
      up_market_capture: 90, down_market_capture: 80, annualized_excess_return: 0.02, information_ratio: 0.5,
    };
    expect(comparisonMetrics(sent)).toEqual(sent);
    expect(comparisonMetrics({ ...sent, strategy_total_return: null })).toEqual({ ...sent, strategy_total_return: null });
    expect(comparisonMetrics({ ...sent, benchmark_total_return: null })).toBeNull();
  });
});

class Throws extends Component<{ children?: ReactNode }> {
  render(): ReactNode {
    throw new Error("Cannot read properties of undefined (reading 'toFixed')");
  }
}

describe("ReportPartBoundary (#860)", () => {
  beforeEach(() => jest.spyOn(console, "error").mockImplementation(() => undefined));
  afterEach(() => jest.mocked(console.error).mockRestore());

  it("keeps a part that throws from blanking the page", () => {
    render(
      <div>
        <p>rest of the report</p>
        <ReportPartBoundary>
          <Throws />
        </ReportPartBoundary>
      </div>,
    );
    expect(screen.getByText("rest of the report")).toBeTruthy();
    expect(screen.getByTestId("report-part-failed")).toHaveTextContent("couldn't be shown");
  });

  it("falls back to The report couldn't be loaded for the whole report", () => {
    render(
      <ReportPartBoundary whole>
        <Throws />
      </ReportPartBoundary>,
    );
    expect(screen.getByTestId("run-report-failed")).toHaveTextContent(/^Couldn't load this run's report\./);
  });
});

describe("the benchmark comparison writes figures with the shared helper (#1003 step 4)", () => {
  // jsdom gives the chart no size, so Recharts warns; any other warning still shows.
  const warn = console.warn;
  beforeEach(() =>
    jest.spyOn(console, "warn").mockImplementation((...args: unknown[]) => {
      if (!String(args[0]).includes("of chart should be greater than 0")) warn(...args);
    }),
  );
  afterEach(() => jest.mocked(console.warn).mockRestore());

  it("writes returns signed to one decimal, ratios to two, and captures as percents, all with a true minus", async () => {
    jest.mocked(fetchRunBenchmarkComparison).mockResolvedValue({
      series: [
        { date: "2026-09-01", strategy_equity: 100, benchmark_equity: 100 },
        { date: "2026-09-02", strategy_equity: 99, benchmark_equity: 98 },
      ],
      metrics: {
        strategy_total_return: -0.028, benchmark_total_return: -0.0354, beta: 0.8123, correlation: -0.4567,
        up_market_capture: 92.34, down_market_capture: 101.2, annualized_excess_return: -0.0123, information_ratio: -0.3912,
        alpha: null,
        unknown: { alpha: "SigmaRail holds no risk-free rate series, so alpha can't be calculated." },
        definitions: { alpha: "The yearly return left after the benchmark's effect and the risk-free rate are taken out." },
      },
    } as never);
    renderPanel();
    const figure = async (label: string | RegExp) => (await screen.findByText(label)).parentElement!;
    expect(await figure("Strategy return")).toHaveTextContent(/^Strategy return−2\.8%$/);
    expect(await figure("SPY return")).toHaveTextContent(/^SPY return−3\.5%$/);
    expect(await figure("Beta / correlation against SPY")).toHaveTextContent(/^Beta \/ correlation against SPY0\.81 \/ −0\.46$/);
    expect(await figure("Up-market capture")).toHaveTextContent(/^Up-market capture92\.3%$/);
    expect(await figure("Down-market capture")).toHaveTextContent(/^Down-market capture101\.2%$/);
    // #1379: the yearly return above the benchmark has its own name. Alpha isn't a number, so it
    // has no tile, and with every drawn tile a number there is no reason line.
    expect(await figure("Return above SPY (annualised from 2 sessions)")).toHaveTextContent(/sessions\)−1\.2%$/);
    expect(screen.queryByText("Alpha")).toBeNull();
    expect(screen.queryByTestId("benchmark-unknown")).toBeNull();
    expect((await figure("Information ratio")).getAttribute("title")).toBe(
      "Information ratio. Return above SPY divided by tracking error against SPY; both scaled to a year of 252 sessions from daily returns.",
    );
    expect(await figure("Information ratio")).toHaveTextContent(/^Information ratio−0\.39$/);
  });

  it("shows the served summary note, and nothing without one (#1394)", async () => {
    const note =
      "This chart uses equity from a backtest's summary. Those points can be up to about a week apart, so a short rise or fall may not show.";
    const answer = {
      points_note: note as string | null,
      series: [
        { date: "2026-09-01", strategy_equity: 100, benchmark_equity: 100 },
        { date: "2026-09-02", strategy_equity: 99, benchmark_equity: 98 },
      ],
      metrics: { strategy_total_return: -0.01, benchmark_total_return: -0.02 },
    };
    jest.mocked(fetchRunBenchmarkComparison).mockResolvedValue(answer as never);
    const { unmount } = renderPanel();
    expect(await screen.findByTestId("points-note")).toHaveTextContent(note);
    unmount();
    jest.mocked(fetchRunBenchmarkComparison).mockResolvedValue({ ...answer, points_note: null } as never);
    renderPanel();
    expect(await screen.findByText("Strategy return")).toBeInTheDocument();
    expect(screen.queryByTestId("points-note")).toBeNull();
  });

  it("shows a dash and the reason for a run with no total return, and keeps the other figures (#1546)", async () => {
    const reason = "The run recorded no total return.";
    jest.mocked(fetchRunBenchmarkComparison).mockResolvedValue({
      series: [
        { date: "2026-09-01", strategy_equity: 100, benchmark_equity: 100 },
        { date: "2026-09-02", strategy_equity: 99, benchmark_equity: 98 },
      ],
      metrics: {
        strategy_total_return: null, benchmark_total_return: -0.0354, beta: 0.8123, correlation: -0.4567,
        up_market_capture: 92.34, down_market_capture: 101.2, annualized_excess_return: -0.0123, information_ratio: -0.3912,
        alpha: null, unknown: { strategy_total_return: reason },
      },
    } as never);
    renderPanel();
    const figure = async (label: string) => (await screen.findByText(label)).parentElement!;
    expect(await figure("Strategy return")).toHaveTextContent(/^Strategy return—$/);
    expect(await figure("SPY return")).toHaveTextContent(/^SPY return−3\.5%$/);
    expect(await figure("Up-market capture")).toHaveTextContent(/^Up-market capture92\.3%$/);
    expect(screen.getByTestId("benchmark-unknown").textContent).toBe(reason);
  });

  it("draws the Alpha tile once alpha is a number (#1379)", async () => {
    jest.mocked(fetchRunBenchmarkComparison).mockResolvedValue({
      series: [
        { date: "2026-09-01", strategy_equity: 100, benchmark_equity: 100 },
        { date: "2026-09-02", strategy_equity: 99, benchmark_equity: 98 },
      ],
      metrics: {
        strategy_total_return: -0.028, benchmark_total_return: -0.0354, beta: 0.8123, correlation: -0.4567,
        up_market_capture: 92.34, down_market_capture: 101.2, annualized_excess_return: -0.0123, information_ratio: -0.3912,
        alpha: 0.0312,
        definitions: { alpha: "The yearly return left after the benchmark's effect and the risk-free rate are taken out." },
      },
    } as never);
    renderPanel();
    const tile = (await screen.findByText("Alpha")).parentElement!;
    expect(tile).toHaveTextContent(/^Alpha\+3\.1%$/);
    expect(tile).toHaveAttribute("title", "Alpha. The yearly return left after the benchmark's effect and the risk-free rate are taken out.");
  });

  it("lists each different reason once, in tile order, and leaves out alpha's and a known figure's (#1379)", () => {
    const flat = "The benchmark's daily return was the same every session, so beta, correlation and alpha can't be calculated.";
    const neverFell = "The benchmark had no falling sessions in the run, so down-market capture can't be calculated.";
    expect(
      unknownReasons({
        strategy_total_return: 0.1, benchmark_total_return: 0.05, alpha: null, beta: null, correlation: null,
        up_market_capture: 90, down_market_capture: null, annualized_excess_return: 0.02, information_ratio: 0.5,
        tracking_error: 0.04, var_95: null, cvar_95: null,
        unknown: { alpha: flat, beta: flat, correlation: flat, down_market_capture: neverFell, information_ratio: "stale" },
      }),
    ).toEqual([flat, neverFell]);
  });

  it("shows a dash in each tile that can't be calculated, and the reason once under the tiles (#1379)", async () => {
    const reason = "The run and the benchmark share fewer than 3 sessions, which is too few to compare their daily returns.";
    const names = ["alpha", "beta", "correlation", "annualized_excess_return", "information_ratio", "up_market_capture", "down_market_capture"];
    jest.mocked(fetchRunBenchmarkComparison).mockResolvedValue({
      series: [
        { date: "2026-09-01", strategy_equity: 100, benchmark_equity: 100 },
        { date: "2026-09-02", strategy_equity: 110, benchmark_equity: 105 },
      ],
      metrics: {
        strategy_total_return: 0.1, benchmark_total_return: 0.05,
        ...Object.fromEntries(names.map((name) => [name, null])),
        unknown: Object.fromEntries(names.map((name) => [name, reason])),
      },
    } as never);
    renderPanel();
    const figure = async (label: string) => (await screen.findByText(label)).parentElement!;
    expect(await figure("Strategy return")).toHaveTextContent(/^Strategy return\+10\.0%$/);
    expect(await figure("Beta / correlation against SPY")).toHaveTextContent(/^Beta \/ correlation against SPY— \/ —$/);
    expect(await figure("Beta / correlation against SPY")).toHaveAttribute("title", "Beta / correlation against SPY");
    expect(await figure("Up-market capture")).toHaveTextContent(/^Up-market capture—$/);
    expect(await figure("Down-market capture")).toHaveTextContent(/^Down-market capture—$/);
    expect(await figure("Information ratio")).toHaveTextContent(/^Information ratio—$/);
    expect(await figure("Return above SPY (annualised from 2 sessions)")).toHaveTextContent(/sessions\)—$/);
    expect(screen.queryByText("Alpha")).toBeNull();
    expect(screen.getByTestId("benchmark-unknown").textContent).toBe(reason);
  });
});
