import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import type { ReactElement } from "react";

import type { BacktestReport } from "../types";
import { annualReturnLabel, benchmarkReasonWords, costsPhrase, metricDefinition, RunVerdict, totalCosts } from "./RunVerdict";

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

/** The served glossary, already loaded with the app shell (#1003): the verdict names its measures by it. */
function renderVerdict(ui: ReactElement, terms: Record<string, string> = { max_drawdown: "Max drawdown", win_rate: "Win rate" }) {
  const client = new QueryClient();
  client.setQueryData(
    ["sigmarail-glossary"],
    Object.entries(terms).map(([id, term]) => ({ id, term, definition: "…", records: [] })),
  );
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("The run report opens with the verdict and the run's settings (#550)", () => {
  it("states the result against the benchmark, with drawdown, trades, win rate and costs", () => {
    renderVerdict(<RunVerdict report={base} trades={14} />);
    expect(screen.getByTestId("run-verdict-sentence")).toHaveTextContent(
      "Returned +5.2% against +3.1% for SPY over the same sessions (+2.1 points).",
    );
    const verdict = screen.getByTestId("run-verdict");
    // #1003: named by the served glossary term, written as a size by the measures table.
    expect(verdict).toHaveTextContent(/Max drawdown\W*8\.4%/);
    expect(verdict).toHaveTextContent(/Trades\W*14/);
    expect(verdict).toHaveTextContent(/Win rate\W*55%/);
    // #577: the headline win rate says which count it is, beside the number.
    expect(verdict).toHaveTextContent(/Win rate\W*55%by closing fill, after fees/);
    expect(verdict).toHaveTextContent(/Fees\W*\$12\.50/);
    expect(screen.getByTitle(/slippage and commission are not included/)).toBeTruthy();
    expect(screen.getByTitle("Share of closing fills above zero.")).toBeTruthy();
    // The Trades hover says what a trade is without naming the engine (#1003).
    expect(
      screen.getByTitle(
        "Closed trades: each sale is matched to the purchases it closes, oldest first, and each matched pair counts as one, so a position bought or sold in parts counts more than once.",
      ),
    ).toBeTruthy();
  });

  it("gives the settings on one line: period, starting cash, costs, benchmark, revision", () => {
    renderVerdict(<RunVerdict report={base} trades={14} />);
    expect(screen.getByTestId("run-settings")).toHaveTextContent(
      "2 Jan 2024 → 28 Mar 2024 · starting equity $100,000 · commission $0.005/share, $1.00 minimum; slippage 5 bps · benchmark SPY · version (save time not on record)",
    );
  });

  it("says what was not recorded instead of showing zero", () => {
    const report: BacktestReport = {
      run_id: "run-2",
      metrics: { total_return: -0.01 },
      costs: { stated: false },
      metric_metadata: { benchmark: { ticker: "SPY", status: "unavailable", reason: "short_series" } },
    };
    renderVerdict(<RunVerdict report={report} trades={null} />);
    expect(screen.getByTestId("run-verdict-sentence")).toHaveTextContent("Returned −1.0%. SPY as benchmark isn't available for this run (too few sessions to compare).");
    // The cards are cells: a value the run didn't record is the missing mark, said on hover (#1003).
    for (const label of ["Max drawdown", "Trades", "Costs"]) {
      const value = within(screen.getByText(label).closest("[data-testid=verdict-metric]") as HTMLElement).getByText("—");
      expect(value).toHaveAttribute("title", "Not recorded for this run");
      // A screen reader hears a sentence, not "dash" (#1003, designer).
      expect(value.closest("[data-testid=verdict-metric]")).toHaveAttribute("aria-label", `${label}: not recorded for this run`);
    }
    expect(screen.getByTestId("run-settings")).toHaveTextContent("starting equity not recorded · no cost model recorded: fees and slippage unknown");
  });

  it("says the trade count is loading rather than unknown while it is read", () => {
    renderVerdict(<RunVerdict report={base} trades="loading" />);
    expect(screen.getByTestId("run-verdict")).toHaveTextContent(/Trades\W*loading…/);
  });

  it("marks annual return from a run shorter than a year", () => {
    expect(annualReturnLabel(base)).toBe("Annual return (annualised from 87 calendar days)");
    expect(annualReturnLabel({ ...base, period: { start: "2020-01-02", end: "2023-12-29" } })).toBe("Annual return");
  });

  it("has no total when a cost term wasn't recorded, and counts a recorded zero (#1486)", () => {
    expect(totalCosts({ ...base, costs: { stated: true, totals: { slippage: 3, commission: 2, fees: 0 } } })?.value).toBe(5);
    expect(totalCosts({ ...base, costs: { stated: true, totals: { slippage: 3, commission: 2, fees: null } } })?.value).toBeNull();
    renderVerdict(<RunVerdict report={{ ...base, costs: { stated: true, totals: { slippage: 3, commission: 2, fees: null } } }} trades={0} />);
    const cost = within(screen.getByText("Trading costs").closest("[data-testid=verdict-metric]") as HTMLElement).getByText("—");
    expect(cost).toHaveAttribute("title", "Not recorded for this run");
    // None closed is a real 0 beside it.
    expect(screen.getByTestId("run-verdict")).toHaveTextContent(/Trades\W*0/);
  });

  it("totals recorded cost terms, and names expression costs", () => {
    expect(totalCosts({ ...base, costs: { stated: true, totals: { slippage: 3, commission: 2, fees: 0.5 } } })).toEqual({
      value: 5.5,
      title: "Trading costs",
      label: "The run's trading costs: fees (commission and fees) and slippage, in dollars.",
    });
    expect(
      costsPhrase({ ...base, costs: { stated: true, terms: { commission: { describe: "1 per order" }, slippage_bps: { expression: {} } } } }),
    ).toBe("costs as stated expressions (commission: 1 per order; slippage_bps (no plain name yet))"); // a term with no served name is marked (#1004)
    expect(metricDefinition(base, "sharpe_ratio")).toMatch(/volatility/);
  });
});

describe("the verdict names its measures as the glossary does (#1003)", () => {
  it("shows whatever term the glossary serves, not a name of its own", () => {
    // Terms no version of the verdict ever wrote, so only the served glossary can put them there.
    renderVerdict(<RunVerdict report={base} trades={14} />, { max_drawdown: "Deepest fall", win_rate: "Share of winners" });
    const verdict = screen.getByTestId("run-verdict");
    expect(verdict).toHaveTextContent(/Deepest fall\W*8\.4%/);
    expect(verdict).toHaveTextContent(/Share of winners\W*55%/);
  });
});


describe("why the benchmark isn't available, in words (#1004)", () => {
  it("words each reason the report writes and marks any other", () => {
    expect(benchmarkReasonWords("benchmark_read_failed")).toBe("it couldn't be read");
    expect(benchmarkReasonWords("short_series")).toBe("too few sessions to compare");
    expect(benchmarkReasonWords("new_reason")).toBe("new_reason (no plain name yet)");
  });
});
