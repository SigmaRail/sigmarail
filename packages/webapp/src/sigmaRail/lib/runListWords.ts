import { versionName } from "./versionWords";
import type { BacktestRunSummary, RunPhase, RunSchedule, RunSessions } from "../types";
import { formatDateTime } from "./format";
import type { MeasureKey } from "./measures";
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

/** One measure of a run's result: the measures table's key and the stored value, null when not recorded. */
export type RunMeasure = { key: MeasureKey; value: number | null };

/**
 * A finished run's result as its three measures (#1003): return, Sharpe and worst drawdown, each
 * its own item so a row can wrap them rather than cut one off. Null for a run that isn't finished.
 */
export function runMeasures(run: BacktestRunSummary): RunMeasure[] | null {
  if (run.status !== "done") return null;
  return [
    { key: "total_return", value: run.total_return ?? null },
    { key: "sharpe_ratio", value: run.sharpe_ratio ?? null },
    { key: "max_drawdown", value: run.max_drawdown ?? null },
  ];
}

/**
 * The headline of a run's row that isn't finished, in words; a finished run's headline is its
 * measures (`runMeasures`), so it has none here. A queued run says it is waiting: what it waits
 * for is not served yet (#451), so the row says so instead of guessing.
 */
export function runHeadline(run: BacktestRunSummary): string | null {
  switch (run.status) {
    case "done":
      return null;
    case "running":
    case "pending":
      return runProgressLine(run) ?? (run.status === "pending" ? "Queued" : "Running");
    case "cancelled":
      // Cancelling records no message (only the status), so a cancelled run is not an error.
      return "This run was cancelled.";
    case "failed":
      return failureWords(run.error_message).sentence;
    default:
      return null;
  }
}

/** The strategy a run belongs to: its title, else its id, else "Strategy not recorded". */
export function runStrategyName(run: BacktestRunSummary): string {
  return run.spec_title || run.ir_id || "Strategy not recorded";
}

/** The strategy version a run used, by when it was saved (#1035); null when not recorded. */
export function runRevision(run: BacktestRunSummary): string | null {
  return versionName(run.ir_content_saved_at, run.ir_content_hash);
}

/**
 * When a run was made, as an instant (#596). The list carries two forms: queued and failed rows
 * give the job's ISO time with its zone ("2026-12-07T17:04:20+00:00"), finished rows the
 * results' time with none ("2026-12-07 21:19:05"), which is UTC too. Null when not recorded.
 */
export function runTime(timestamp: string | null | undefined): Date | null {
  const text = String(timestamp ?? "").trim();
  if (!text) return null;
  const iso = text.replace(" ", "T");
  const zoned = /(Z|[+-]\d{2}:?\d{2})$/.test(iso) ? iso : `${iso}Z`;
  const date = new Date(zoned);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** A run's time in Studio's one form, in the viewer's time zone: "7 Dec 2026, 13:19" (#1003). */
export function runTimeLabel(timestamp: string | null | undefined): string | null {
  const date = runTime(timestamp);
  return date ? formatDateTime(date) : null;
}

/** Live runs first, then newest first by when each was made; a run with no time goes last. */
export function byRunTime<T extends Pick<BacktestRunSummary, "status" | "run_timestamp">>(runs: T[]): T[] {
  const at = (run: T) => runTime(run.run_timestamp)?.getTime() ?? -Infinity;
  return [...runs].sort((a, b) => Number(isLiveRun(b)) - Number(isLiveRun(a)) || at(b) - at(a));
}

/**
 * A run's timing in the Spec's own words (#842): the served title of its schedule ("Trade at the
 * close"), else the stored value as is, else null when the run recorded no schedule.
 */
export function runTiming(schedule: RunSchedule | null | undefined): string | null {
  if (!schedule?.decide) return null;
  return schedule.title || schedule.decide;
}

type InProgress = {
  status?: string | null;
  phase?: RunPhase | null;
  sessions?: RunSessions | null;
  progress_pct?: number | null;
};

/**
 * Where an unfinished run is, in plain words (#861): the served phase title, and while it
 * simulates, the session it is on ("Simulating 2026-03-14, session 70 of 252"). Null when the
 * server says nothing about it.
 */
export function runProgressLine(run: InProgress): string | null {
  const phase = run.phase;
  const title = phase?.title || null;
  const sessions = run.sessions;
  if (phase?.code === "simulating" && sessions) {
    const at = sessions.date ? ` ${sessions.date},` : "";
    return `${title ?? "Simulating"}${at} session ${sessions.done} of ${sessions.total}`;
  }
  if (title) return title;
  if (run.status === "running" && run.progress_pct != null && run.progress_pct > 0) {
    return `Simulating: ${Math.round(Math.min(1, run.progress_pct) * 100)}% done`;
  }
  return null;
}

/** How far a simulating run is, 0–1, or null when not known: sessions first, else progress_pct. */
export function runProgressFraction(run: InProgress): number | null {
  if (run.phase && run.phase.code !== "simulating") return null;
  const sessions = run.sessions;
  if (sessions && sessions.total > 0) return Math.min(1, Math.max(0, sessions.done / sessions.total));
  if (run.progress_pct != null && run.progress_pct > 0) return Math.min(1, run.progress_pct);
  return null;
}

/**
 * The runs a person can't tell apart without their id (#1004, designer): same strategy, period,
 * timing and time run. Only these rows show their Backtest badge; every other row reads by its words.
 */
export function runsAlike(runs: BacktestRunSummary[]): Set<string> {
  const key = (run: BacktestRunSummary) =>
    [runStrategyName(run), run.period_start ?? "", run.period_end ?? "", runTiming(run.schedule) ?? "", runTimeLabel(run.run_timestamp) ?? ""].join("|");
  const counts = new Map<string, number>();
  for (const run of runs) counts.set(key(run), (counts.get(key(run)) ?? 0) + 1);
  return new Set(runs.filter((run) => (counts.get(key(run)) ?? 0) > 1).map((run) => run.run_id));
}
