import { render, screen } from "@testing-library/react";

import type { BacktestReport } from "../types";
import { annualReturnLabel, costsPhrase, metricDefinition, RunVerdict, totalCosts } from "./RunVerdict";

const base: BacktestReport = {
  run_id: "run-1",
  status: "completed",
  period: { start: "2024-01-02", end: "2024-03-28" },
  metrics: {
    total_return: 0.052,
    benchmark_return: 0.031,
    relative_return: 0.021,
    max_drawdown: 0.084,
    win_rate: 0.55,
    total_fees: 12.5,
    start_equity: 100000,
    annual_return: 0.24,
  },
  costs: { stated: true, commission_per_share: 0.005, commission_minimum: 1, slippage_bps: 5 },
  metric_metadata: { benchmark: { ticker: "SPY", status: "available" } },
  rate_definitions: { "metrics.win_rate": "Share of closing fills above zero." },
  provenance: { ir_content_hash: "abcdef0123456789" },
};

describe("The run report opens with the verdict and the run's settings (#550)", () => {
  it("states the result against the benchmark, with drawdown, trades, win rate and costs", () => {
    render(<RunVerdict report={base} trades={14} />);
    expect(screen.getByTestId("run-verdict-sentence")).toHaveTextContent(
      "Returned 5.2% against 3.1% for SPY over the same sessions (+2.1 points).",
    );
    const verdict = screen.getByTestId("run-verdict");
    expect(verdict).toHaveTextContent(/Worst drawdown\W*8\.4%/);
    expect(verdict).toHaveTextContent(/Trades\W*14/);
    expect(verdict).toHaveTextContent(/Win rate\W*55%/);
    // #577: the headline win rate says which count it is, beside the number.
    expect(verdict).toHaveTextContent(/Win rate\W*55%by closing fill, after fees/);
    expect(verdict).toHaveTextContent(/Fees\W*\$12\.5/);
    expect(screen.getByTitle(/slippage and commission are not included/)).toBeTruthy();
    expect(screen.getByTitle("Share of closing fills above zero.")).toBeTruthy();
  });

  it("gives the settings on one line: period, starting cash, costs, benchmark, revision", () => {
    render(<RunVerdict report={base} trades={14} />);
    expect(screen.getByTestId("run-settings")).toHaveTextContent(
      "2024-01-02 → 2024-03-28 · starting equity $100,000 · commission $0.005/share, $1 minimum; slippage 5 bps · benchmark SPY · strategy revision abcdef012345",
    );
  });

  it("says what was not recorded instead of showing zero", () => {
    const report: BacktestReport = {
      run_id: "run-2",
      metrics: { total_return: -0.01 },
      costs: { stated: false },
      metric_metadata: { benchmark: { ticker: "SPY", status: "unavailable", reason: "short_series" } },
    };
    render(<RunVerdict report={report} trades={null} />);
    expect(screen.getByTestId("run-verdict-sentence")).toHaveTextContent("Returned -1.0%. SPY as benchmark isn't available for this run (short series).");
    const verdict = screen.getByTestId("run-verdict");
    expect(verdict).toHaveTextContent(/Worst drawdown\W*not recorded/);
    expect(verdict).toHaveTextContent(/Trades\W*not recorded/);
    expect(verdict).toHaveTextContent(/Costs\W*not recorded/);
    expect(screen.getByTestId("run-settings")).toHaveTextContent("starting equity not recorded · no cost model recorded: fees and slippage unknown");
  });

  it("says the trade count is loading rather than unknown while it is read", () => {
    render(<RunVerdict report={base} trades="loading" />);
    expect(screen.getByTestId("run-verdict")).toHaveTextContent(/Trades\W*loading…/);
  });

  it("marks annual return from a run shorter than a year", () => {
    expect(annualReturnLabel(base)).toBe("Annual return (annualised from 87 calendar days)");
    expect(annualReturnLabel({ ...base, period: { start: "2020-01-02", end: "2023-12-29" } })).toBe("Annual return");
  });

  it("totals recorded cost terms, and names expression costs", () => {
    expect(totalCosts({ ...base, costs: { stated: true, totals: { slippage: 3, commission: 2, fees: 0.5 } } })).toEqual({
      value: 5.5,
      title: "Trading costs",
      label: "The run's trading costs: fees (commission and fees) and slippage, in dollars.",
    });
    expect(
      costsPhrase({ ...base, costs: { stated: true, terms: { commission: { describe: "1 per order" }, slippage_bps: { expression: {} } } } }),
    ).toBe("costs as stated expressions (commission: 1 per order; slippage bps)");
    expect(metricDefinition(base, "sharpe_ratio")).toMatch(/volatility/);
  });
});
