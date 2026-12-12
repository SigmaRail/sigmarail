import { readFileSync } from "node:fs";
import { join } from "node:path";
import { formatMeasure, glossaryTerms, MEASURES, measureLabel, measureTitle, type MeasureKey } from "./measures";

// #1003: one row per measure. A measure with a glossary entry is named by the entry's served
// term (Architect on #1003, ADR 0083); the others keep Studio's label until the glossary has one.

/** The glossary the backend serves (ADR 0083): the Spec package's own copy. */
const served: { entries: Array<{ id: string; term: string; definition: string }> } = JSON.parse(
  readFileSync(join(__dirname, "../../../../sigmarail-spec/src/sigmarail_spec/data/glossary.json"), "utf8"),
);
const terms = glossaryTerms(served.entries);

/**
 * The measures with no glossary entry yet, named by Studio until the Spec adds one (#1005).
 * This list can only shrink: each entry the glossary gains comes off it.
 */
const WITHOUT_GLOSSARY_ENTRY = [
  "alpha",
  "annual_return",
  "average_win_loss_ratio",
  "benchmark_return",
  "beta",
  "end_equity",
  "entry_price",
  "exit_price",
  "information_ratio",
  "mae_pct",
  "mark_price",
  "mfe_pct",
  "profit_factor",
  "relative_return",
  "sharpe_ratio",
  "sortino_ratio",
  "spy_return",
  "start_equity",
  "total_fees",
  "total_orders",
];

describe("the measures table (#1003)", () => {
  it("gives every measure either a glossary id or a label of Studio's own, never both", () => {
    for (const [key, rule] of Object.entries(MEASURES)) {
      expect([key, Boolean(rule.glossary) !== Boolean(rule.label)]).toEqual([key, true]);
    }
  });

  it("names only glossary ids the backend serves", () => {
    for (const [key, rule] of Object.entries(MEASURES)) {
      if (rule.glossary) expect([key, terms[rule.glossary] ?? null]).not.toEqual([key, null]);
    }
  });

  it("lists exactly the measures that wait for a glossary entry", () => {
    const waiting = Object.entries(MEASURES)
      .filter(([, rule]) => !rule.glossary)
      .map(([key]) => key)
      .sort();
    expect(waiting).toEqual(WITHOUT_GLOSSARY_ENTRY);
  });

  it("names a measure with an entry by the served term", () => {
    expect(measureLabel("max_drawdown", terms)).toBe("Max drawdown");
    expect(measureLabel("total_return", terms)).toBe("Total return");
    expect(measureLabel("win_rate", terms)).toBe("Win rate");
    // The term is what is served, whatever it says.
    expect(measureLabel("max_drawdown", { max_drawdown: "Worst drawdown" })).toBe("Worst drawdown");
  });

  it("names a measure with no entry by Studio's label", () => {
    expect(measureLabel("sharpe_ratio", terms)).toBe("Sharpe");
    expect(measureLabel("entry_price", terms)).toBe("Entry price");
    expect(measureLabel("mae_pct", terms)).toBe("Largest move against");
    expect(measureLabel("mfe_pct", terms)).toBe("Largest move in favour");
  });

  it("names the benchmark's return by its ticker when known", () => {
    expect(measureLabel("benchmark_return", terms, { benchmarkTicker: "SPY" })).toBe("Benchmark return (SPY)");
    expect(measureLabel("benchmark_return", terms, { benchmarkTicker: null })).toBe("Benchmark return");
  });

  it("writes an unknown key as words, never a field name", () => {
    expect(measureLabel("tracking_error", terms)).toBe("Tracking error");
  });

  it("falls back to the glossary id in words when the glossary could not load", () => {
    expect(measureLabel("max_drawdown", {})).toBe("Max drawdown");
  });

  it("gives a short form only with the long form as its hover text", () => {
    expect(measureLabel("mae_pct", terms, { short: true })).toBe("MAE");
    expect(measureTitle("mae_pct", terms)).toBe("Largest move against");
    expect(measureLabel("max_drawdown", terms, { short: true })).toBe("Max DD");
    expect(measureTitle("max_drawdown", terms)).toBe("Max drawdown");
    // A measure with no short form gives its long label for both.
    expect(measureLabel("sharpe_ratio", terms, { short: true })).toBe("Sharpe");
  });
});

describe("formatMeasure: one sign rule and one number of decimals per measure (#1003)", () => {
  it("writes worst drawdown as a size: no sign, 1 decimal, whichever sign is stored", () => {
    expect(formatMeasure("max_drawdown", -0.1571)).toBe("15.7%");
    expect(formatMeasure("max_drawdown", 0.1571)).toBe("15.7%");
  });

  it("signs returns, with 1 decimal, and no sign on zero", () => {
    expect(formatMeasure("total_return", 0.155)).toBe("+15.5%");
    expect(formatMeasure("total_return", -0.162)).toBe("−16.2%");
    expect(formatMeasure("total_return", 0)).toBe("0.0%");
    expect(formatMeasure("annual_return", 0.0812)).toBe("+8.1%");
    expect(formatMeasure("benchmark_return", 0.2)).toBe("+20.0%");
  });

  it("writes the return against the benchmark in points", () => {
    expect(formatMeasure("relative_return", -0.0512)).toBe("−5.1 pts");
  });

  it("writes ratios with 2 decimals and the true minus sign", () => {
    expect(formatMeasure("sharpe_ratio", 0.591)).toBe("0.59");
    expect(formatMeasure("sharpe_ratio", -2.814)).toBe("−2.81");
    expect(formatMeasure("average_win_loss_ratio", 1.234)).toBe("1.23");
  });

  it("writes win rates in whole percent, no sign", () => {
    expect(formatMeasure("win_rate", 0.47)).toBe("47%");
    expect(formatMeasure("closed_record_win_rate", 0.6971)).toBe("70%");
  });

  it("writes account money with no cents and fees and prices with cents", () => {
    expect(formatMeasure("start_equity", 100000)).toBe("$100,000");
    expect(formatMeasure("end_equity", 131234.56)).toBe("$131,235");
    expect(formatMeasure("total_fees", 462.617)).toBe("$462.62");
    expect(formatMeasure("entry_price", 60.549)).toBe("$60.55");
  });

  it("writes counts with thousands separators", () => {
    expect(formatMeasure("total_orders", 12380)).toBe("12,380");
  });

  it("writes the largest moves against and in favour as sizes", () => {
    expect(formatMeasure("mae_pct", -0.042)).toBe("4.2%");
    expect(formatMeasure("mfe_pct", 0.113)).toBe("11.3%");
  });

  it("gives the missing mark for no value", () => {
    expect(formatMeasure("max_drawdown", null)).toBe("—");
    expect(formatMeasure("sharpe_ratio", undefined)).toBe("—");
  });

  it("writes an unknown key as a number with 2 decimals", () => {
    expect(formatMeasure("tracking_error" as MeasureKey, 0.1234)).toBe("0.12");
  });
});
