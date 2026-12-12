import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { Component, type ReactNode } from "react";
import { fetchRunBenchmarkComparison } from "../../api/backtests";
import { ReportPartBoundary } from "../RunReportStatus";
import { BenchmarkComparisonPanel, completeMetrics } from "./BenchmarkComparisonPanel";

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
  it("says it isn't ready, with Retry, instead of blanking the page", async () => {
    jest.mocked(fetchRunBenchmarkComparison).mockResolvedValue({
      series: [],
      metrics: {},
      error: "strategy equity series not available",
    } as never);
    renderPanel();
    expect(await screen.findByTestId("benchmark-not-ready")).toHaveTextContent("isn't ready yet");
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });

  it("shows figures only when every one was sent", () => {
    expect(completeMetrics({})).toBeNull();
    expect(completeMetrics({ beta: 1 })).toBeNull();
    const full = {
      strategy_total_return: 0.1, benchmark_total_return: 0.05, beta: 1, correlation: 0.8,
      up_market_capture: 90, down_market_capture: 80, alpha_annualized: 0.02, information_ratio: 0.5,
    };
    expect(completeMetrics(full)).toEqual(full);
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
