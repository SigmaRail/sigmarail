import { fetchBacktestReport, fetchBacktestRuns, fetchRunClosedTrades } from "../api/backtests";

/**
 * The example strategy's latest finished run whose results and trades load (#688 review): the
 * walk's last steps show them, and a run whose report fails would spotlight nothing. Null when
 * no recent run loads, and the walk ends at Execution.
 */
export async function exampleRunThatLoads(irId: string, tries = 3): Promise<string | null> {
  const runs = await fetchBacktestRuns({ irId, status: "done", limit: tries });
  for (const run of runs) {
    try {
      await Promise.all([fetchBacktestReport(run.run_id), fetchRunClosedTrades(run.run_id, 1)]);
      return run.run_id;
    } catch {
      // Try the next one.
    }
  }
  return null;
}
