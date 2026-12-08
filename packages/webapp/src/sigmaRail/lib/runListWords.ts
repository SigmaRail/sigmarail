import type { BacktestRunSummary } from "../types";
import { failureWords } from "./runFailureWords";

/** A run's status as a word (#553): readable without colour and by a screen reader. */
export function runStatusWord(status: string | null | undefined): string {
  switch (status) {
    case "pending":
      return "Queued";
    case "running":
      return "Running";
    case "done":
      return "Done";
    case "failed":
      return "Failed";
    case "cancelled":
      return "Cancelled";
    default:
      return status ? status.charAt(0).toUpperCase() + status.slice(1) : "Status not recorded";
  }
}

/** True while a run is queued or running: the list keeps these at the top and refreshes them. */
export function isLiveRun(run: Pick<BacktestRunSummary, "status">): boolean {
  return run.status === "pending" || run.status === "running";
}

function pct(value: number, signed = false): string {
  const text = `${(value * 100).toFixed(1)}%`;
  return signed && value > 0 ? `+${text}` : text;
}

/**
 * The headline of a run's row, in words. A finished run gives its return, Sharpe and worst
 * drawdown, each "not recorded" when the run did not record it (never 0). A queued run says it is
 * waiting: what it waits for is not served yet (#451), so the row says so instead of guessing.
 */
export function runHeadline(run: BacktestRunSummary): string {
  switch (run.status) {
    case "done": {
      const ret = run.total_return != null ? pct(run.total_return, true) : "not recorded";
      const sharpe = run.sharpe_ratio != null ? run.sharpe_ratio.toFixed(2) : "not recorded";
      const dd = run.max_drawdown != null ? pct(Math.abs(run.max_drawdown)) : "not recorded";
      return `Return ${ret} · Sharpe ${sharpe} · worst drawdown ${dd}`;
    }
    case "running":
      return run.progress_pct != null
        ? `Running: ${Math.round(Math.min(1, Math.max(0, run.progress_pct)) * 100)}% done`
        : "Running: progress not recorded";
    case "pending":
      return "Waiting to start: what it waits for is not recorded";
    case "cancelled":
      // Cancelling records no message (only the status), so a cancelled run is not an error.
      return "This run was cancelled.";
    case "failed":
      return failureWords(run.error_message).sentence;
    default:
      return "";
  }
}

/** The strategy a run belongs to: its title, else its id, else "Strategy not recorded". */
export function runStrategyName(run: BacktestRunSummary): string {
  return run.spec_title || run.ir_id || "Strategy not recorded";
}

/** The strategy revision a run used, as a short hash, or null when not recorded. */
export function runRevision(run: BacktestRunSummary): string | null {
  return run.ir_content_hash ? `revision #${run.ir_content_hash.slice(0, 8)}` : null;
}
