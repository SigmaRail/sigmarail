import type { BacktestReport } from "../types";
import { annualReturnLabel, metricDefinition, runSessions, sessionAnnualisedLabel } from "./RunVerdict";
import { annualisedAlphaDefinition, annualisedAlphaLabel } from "./workbench/BenchmarkComparisonPanel";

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
    for (const key of ["sharpe_ratio", "sortino_ratio", "alpha"]) {
      expect(metricDefinition(shortRun, key)).toMatch(/252 sessions|yearly rate/);
    }
  });

  it("marks the benchmark panel's alpha as annualised, with its basis", () => {
    expect(annualisedAlphaLabel(67)).toBe("Alpha (annualised from 67 sessions)");
    expect(annualisedAlphaLabel(300)).toBe("Alpha (annualised)");
    expect(annualisedAlphaDefinition("SPY", 67)).toMatch(/above SPY, multiplied by 252 sessions.*from 67 sessions/);
  });
});
