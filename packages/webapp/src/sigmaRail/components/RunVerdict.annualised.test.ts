import type { BacktestReport } from "../types";
import { annualReturnLabel, metricDefinition, runSessions, sessionAnnualisedLabel } from "./RunVerdict";
import { returnAboveDefinition, returnAboveLabel } from "./workbench/BenchmarkComparisonPanel";

// The live run of the finding: 95 calendar days, 67 sessions.
const shortRun = {
  run_id: "4fdebd57",
  period: { start: "2026-09-01", end: "2026-12-04" },
  metric_metadata: { benchmark: { ticker: "SPY", status: "available", observation_count: 67 } },
} as unknown as BacktestReport;
const yearRun = { ...shortRun, period: { start: "2024-01-02", end: "2025-06-30" } } as BacktestReport;
const noSessions = { ...shortRun, metric_metadata: { benchmark: { ticker: "SPY", status: "unavailable" } } } as BacktestReport;

describe("annualised metrics on a short run (#550)", () => {
  it("says annual return is from calendar days, and names the sessions when recorded", () => {
    expect(annualReturnLabel(shortRun)).toBe("Annual return (annualised from 95 calendar days, 67 sessions)");
    expect(annualReturnLabel(noSessions)).toBe("Annual return (annualised from 95 calendar days)");
    expect(annualReturnLabel(yearRun)).toBe("Annual return");
    expect(runSessions(noSessions)).toBeNull();
  });

  it("marks Sharpe, Sortino and alpha as annualised from the run's sessions, with a definition", () => {
    expect(sessionAnnualisedLabel(shortRun, "sharpe_ratio")).toBe("Sharpe (annualised from 67 sessions)");
    expect(sessionAnnualisedLabel(shortRun, "sortino_ratio")).toBe("Sortino (annualised from 67 sessions)");
    expect(sessionAnnualisedLabel(shortRun, "alpha")).toBe("Alpha (annualised from 67 sessions)");
    expect(sessionAnnualisedLabel(noSessions, "sharpe_ratio")).toBe("Sharpe (annualised from under a year)");
    expect(sessionAnnualisedLabel(yearRun, "sharpe_ratio")).toBe("Sharpe");
    expect(sessionAnnualisedLabel(shortRun, "total_return")).toBeNull();
    for (const key of ["sharpe_ratio", "sortino_ratio"]) {
      expect(metricDefinition(shortRun, key)).toMatch(/252 sessions|yearly rate/);
    }
    // #1379: alpha is no longer described as LEAN's figure; the report serves the full definition.
    expect(metricDefinition(shortRun, "alpha")).toBe(
      "The yearly return left after the benchmark's effect and the risk-free rate are taken out.",
    );
    const served = { ...shortRun, rate_definitions: { "metrics.alpha": "Served alpha definition." } } as BacktestReport;
    expect(metricDefinition(served, "alpha")).toBe("Served alpha definition.");
  });

  it("names the benchmark panel's yearly return above the benchmark for what it is, not alpha (#1379)", () => {
    expect(returnAboveLabel("SPY", 67)).toBe("Return above SPY (annualised from 67 sessions)");
    expect(returnAboveLabel("QQQ", 300)).toBe("Return above QQQ (annualised)");
    expect(returnAboveDefinition("SPY", 300)).toBe(
      "Average daily return above SPY, multiplied by 252 sessions to a yearly rate. It is not adjusted for beta or the risk-free rate, so it is not alpha.",
    );
    expect(returnAboveDefinition("SPY", 67)).toBe(
      "Average daily return above SPY, multiplied by 252 sessions to a yearly rate. It is not adjusted for beta or the risk-free rate, so it is not alpha. It is scaled up from 67 sessions, so it can be large and unstable.",
    );
  });
});
