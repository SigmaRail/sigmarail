/** The Dashboard's backtests (issue 1654): which jobs it lists, in what order, and their words. */

import { runTime } from "../lib/runListWords";
import type { BacktestJobListItem } from "../types";

export const UNKNOWN = "Unknown";

/** The running jobs, then the waiting ones with the one that has waited longest first. */
export function runningAndWaiting(jobs: BacktestJobListItem[]): BacktestJobListItem[] {
  const waitingSince = (job: BacktestJobListItem) => runTime(job.submitted_at)?.getTime() ?? Infinity;
  const running = jobs.filter((job) => job.status === "running");
  const waiting = jobs.filter((job) => job.status === "pending").sort((a, b) => waitingSince(a) - waitingSince(b));
  return [...running, ...waiting];
}

/** How long a run still has, to the minute: "about 4 min". Unknown when the server gives no estimate. */
export function timeLeftWords(seconds: number | null | undefined): string {
  if (seconds == null || !(seconds > 0)) return UNKNOWN;
  return `about ${Math.max(1, Math.round(seconds / 60))} min`;
}

/** When the viewer's day `now` is in began: "finished today" is counted from here. */
export const startOfDay = (now: Date = new Date()): Date => new Date(now.getFullYear(), now.getMonth(), now.getDate());

/** The run a job's row opens on Runs. */
export const runIdOf = (job: BacktestJobListItem): string => (typeof job.run_id === "string" && job.run_id ? job.run_id : job.job_id);
