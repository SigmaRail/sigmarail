import { closedWinRateWords } from "./ClosedTradesTable";
import { formatMetricValue, metricLabel, shownMetricEntries } from "./metricWords";

/** Served glossary terms for the three run measures it names (ADR 0083). */
const TERMS = { total_return: "Total return", max_drawdown: "Max drawdown", win_rate: "Win rate" };
import { WIN_RATE_BASIS } from "./RunVerdict";

// #577: run 4fdebd57's Metrics showed field names and values without units.
describe("Metrics in plain words with units (#577)", () => {
  it("names every served metric in words, never as a field name", () => {
    const served = [
      "total_return", "annual_return", "sharpe_ratio", "sortino_ratio", "max_drawdown", "win_rate",
      "profit_factor", "average_win_loss_ratio", "closed_record_win_rate", "total_orders", "total_fees",
      "start_equity", "end_equity", "benchmark_return", "relative_return", "spy_return", "alpha", "beta",
      "information_ratio",
    ];
    for (const key of served) {
      const label = metricLabel(key, TERMS, "SPY");
      expect(label).not.toContain("_");
      expect(label).not.toBe(key.replace(/_/g, " "));
    }
    expect(metricLabel("average_win_loss_ratio", TERMS)).toBe("Average win ÷ average loss");
    expect(metricLabel("relative_return", TERMS)).toBe("Return vs benchmark");
    expect(metricLabel("benchmark_return", TERMS, "SPY")).toBe("Benchmark return (SPY)");
    expect(metricLabel("benchmark_return", TERMS, null)).toBe("Benchmark return");
    // A measure with a glossary entry is named by the served term (#1003).
    expect(metricLabel("max_drawdown", { ...TERMS, max_drawdown: "Worst drawdown" })).toBe("Worst drawdown");
  });

  it("says which count each win rate is taken over", () => {
    expect(WIN_RATE_BASIS.win_rate).toBe("by closing fill, after fees");
    expect(WIN_RATE_BASIS.closed_record_win_rate).toBe("by closed trade, before fees");
  });

  it("shows dollars with $, rates in percent and the relative return in points (#1003's rules)", () => {
    expect(formatMetricValue("total_fees", 284.4)).toBe("$284.40");
    expect(formatMetricValue("start_equity", 100000)).toBe("$100,000");
    expect(formatMetricValue("end_equity", 131234.56)).toBe("$131,235");
    expect(formatMetricValue("closed_record_win_rate", 0.6971)).toBe("70%");
    expect(formatMetricValue("win_rate", 0.76)).toBe("76%");
    expect(formatMetricValue("total_return", -0.0512)).toBe("−5.1%");
    expect(formatMetricValue("max_drawdown", -0.1571)).toBe("15.7%");
    expect(formatMetricValue("relative_return", -0.0512)).toBe("−5.1 pts");
    expect(formatMetricValue("relative_return", 0.1)).toBe("+10.0 pts");
    expect(formatMetricValue("total_orders", 412)).toBe("412");
    expect(formatMetricValue("average_win_loss_ratio", 1.234)).toBe("1.23");
    expect(formatMetricValue("total_fees", null)).toBe("—");
  });

  it("drops the SPY return when it repeats the benchmark return, and keeps a served measure with no value", () => {
    // A measure the run didn't record keeps its card, so two runs show each measure in the same place
    // (designer on c2b3f1a7).
    const shown = shownMetricEntries({ total_return: 0.3, benchmark_return: 0.2, spy_return: 0.2, alpha: null });
    expect(shown).toEqual([["total_return", 0.3], ["benchmark_return", 0.2], ["alpha", null]]);
    // Without a benchmark return the SPY return is the only one, so it stays.
    expect(shownMetricEntries({ spy_return: 0.2 }).map(([k]) => k)).toEqual(["spy_return"]);
  });
});

describe("The Trades tab's win rate says what it counts (#577)", () => {
  it("names the count and its basis beside the number", () => {
    expect(closedWinRateWords(122, 175, 175)).toBe("122 of 175 closed trades made money before fees (70%)");
  });

  it("says when only part of the closed trades are loaded", () => {
    expect(closedWinRateWords(300, 500, 640)).toBe(
      "300 of 500 loaded of 640 closed trades made money before fees (60%)",
    );
  });
});
