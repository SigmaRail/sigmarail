/**
 * Running a strategy from its own page (#436): the settings of its last run, which tab holds its
 * problems, and the words the dialog uses for a strategy that can't run.
 */
import { RUN_COST_FIELDS, type RunCosts, type RunCostsDraft } from "./runCosts";

/** A run's dates and stated costs, as its job record stores them. */
export type LastRunSettings = {
  runId: string;
  start_date: string;
  end_date: string;
  /** Null when the run's costs aren't the three per-share fields (or weren't stored). */
  costs: RunCosts | null;
  /** The run's starting cash and benchmark, as the job admitted them (only these two are allowed). */
  extraEnv: Record<string, string>;
};

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

/**
 * The settings a job record stored for its run, or null when it stored no dates. Costs are kept
 * only when every per-share field is a number: expression costs (ADR 0046) aren't entered here.
 */
export function lastRunSettings(job: unknown): LastRunSettings | null {
  if (!job || typeof job !== "object") return null;
  const record = job as Record<string, unknown>;
  const start = String(record.start_date ?? "").slice(0, 10);
  const end = String(record.end_date ?? "").slice(0, 10);
  if (!ISO_DAY.test(start) || !ISO_DAY.test(end)) return null;
  const stored = record.cost_assumptions;
  let costs: RunCosts | null = null;
  if (stored && typeof stored === "object") {
    const values = stored as Record<string, unknown>;
    const out = {} as RunCosts;
    let complete = true;
    for (const { key } of RUN_COST_FIELDS) {
      const value = values[key];
      if (typeof value !== "number" || !Number.isFinite(value)) complete = false;
      else out[key] = value;
    }
    costs = complete ? out : null;
  }
  const extraEnv: Record<string, string> = {};
  const evaluation = record.evaluation;
  if (evaluation && typeof evaluation === "object") {
    for (const key of ["initial-cash", "benchmark"] as const) {
      const value = (evaluation as Record<string, unknown>)[key];
      if (value != null && String(value).trim()) extraEnv[key] = String(value).trim();
    }
  }
  return { runId: String(record.run_id ?? record.job_id ?? ""), start_date: start, end_date: end, costs, extraEnv };
}

/** Costs as the dialog's fields hold them. */
export function costsDraft(costs: RunCosts): RunCostsDraft {
  const draft = {} as RunCostsDraft;
  for (const { key } of RUN_COST_FIELDS) draft[key] = String(costs[key]);
  return draft;
}

const TAB_ORDER = ["universe", "alpha", "portfolio", "risk", "execution"] as const;

/** The editor tab that shows the first problem, so "Show problems" can open it. */
export function firstProblemTab(diagnostics: { path: string }[]): string | null {
  for (const tab of TAB_ORDER) {
    if (diagnostics.some((d) => d.path === tab || d.path.startsWith(`${tab}.`) || d.path.startsWith(`${tab}[`))) {
      return tab;
    }
  }
  return diagnostics.length > 0 ? "settings" : null;
}

/** How the dialog's strategy list marks a legacy strategy (ADR 0025): kept history, not version 3. */
export function strategyRunNote(spec: { schema_status?: unknown }): string | null {
  return spec.schema_status && spec.schema_status !== "v3" ? "legacy" : null;
}
