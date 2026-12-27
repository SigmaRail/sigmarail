import { servedLabel } from "./servedTitle";
import type { BacktestSection } from "../routes";
import type { BacktestReport } from "../types";

/**
 * The served highlights Studio leaves out, by their served name (#536, #1003): those that repeat
 * a measure the Metrics grid shows in the measures table's form, and "Model ir_id: <id>", whose
 * strategy the run's heading names (the id is under the run header's Details). The report keeps
 * every line as it returns it to every client, MCP included.
 */
// A stopgap until the data area serves values here, not text (#1045): delete it with that fix;
// "Worst drawdown" covers #1005's rename of the measure.
const SHOWN_ELSEWHERE = /^(Total return|Sharpe|Max drawdown|Worst drawdown|Orders|Model ir_id):/;

/** A backtest report highlight as Studio shows it; null for a line not to show. */
export function highlightWords(highlight: string): string | null {
  return SHOWN_ELSEWHERE.test(highlight) ? null : highlight;
}

/** Codes of the report warnings meant for developers: which build ran, not how to read the results. */
const DEVELOPER_WARNINGS = new Set(["commit_not_recorded"]);

/**
 * The report's warnings, split into those for the person reading the results and those for
 * Technical details (#548). Found by code, and shown in the served words (#1562).
 */
export function splitWarnings(report: Pick<BacktestReport, "warnings" | "warning_details">): {
  reader: string[];
  developer: string[];
} {
  const developer = (report.warning_details ?? [])
    .filter((detail) => DEVELOPER_WARNINGS.has(detail.code))
    .map((detail) => detail.message);
  return { reader: (report.warnings ?? []).filter((warning) => !developer.includes(warning)), developer };
}

/** Plain names for the report's provenance keys (#552); an unknown key reads as its exact name, marked (#1004). */
const PROVENANCE_NAMES: Record<string, string> = {
  git_commit: "Code commit",
  git_branch: "Code branch",
  image: "Runtime image",
  ir_schema_version: "Strategy schema version",
  ir_content_hash: "Version id",
  strategy_lineage: "Strategy lineage",
};

export function provenanceName(key: string): string {
  return PROVENANCE_NAMES[key] ?? servedLabel({ text: key, exact: key, source: "none" });
}

/** A provenance value as text: objects and lists as JSON, never "[object Object]". */
export function provenanceValue(value: unknown): string {
  if (value != null && typeof value === "object") {
    try {
      return JSON.stringify(value, null, 1);
    } catch {
      return "(not shown: unreadable value)";
    }
  }
  return String(value);
}

/** The report's sections as a person reads them, grouped (#552). */
export const SECTION_NAMES: Record<BacktestSection, string> = {
  overview: "Overview",
  trades: "Trades",
  attribution: "Attribution",
  scrubber: "Day by day",
  universe: "Universe",
  alpha: "Alpha",
  portfolio: "Portfolio",
  risk: "Risk",
  execution: "Execution",
};

export const RESULT_SECTIONS: BacktestSection[] = ["overview", "trades", "attribution", "scrubber"];
/** The five slots in pipeline order. */
export const SLOT_SECTIONS: BacktestSection[] = ["universe", "alpha", "portfolio", "risk", "execution"];
