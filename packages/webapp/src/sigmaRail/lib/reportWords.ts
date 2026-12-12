import type { BacktestSection } from "../routes";

/**
 * The served highlights Studio leaves out, by their served name (#536, #1003): those that repeat
 * a measure the Metrics grid shows in the measures table's form, and "Model ir_id: <id>", whose
 * strategy the run's heading names (the id is under the run header's Details). The report keeps
 * every line as it returns it to every client, MCP included.
 */
// A stopgap until the data area serves values here, not text (filed by the Architect on #1003);
// "Worst drawdown" covers #1005's rename of the measure.
const SHOWN_ELSEWHERE = /^(Total return|Sharpe|Max drawdown|Worst drawdown|Orders|Model ir_id):/;

/** A backtest report highlight as Studio shows it; null for a line not to show. */
export function highlightWords(highlight: string): string | null {
  return SHOWN_ELSEWHERE.test(highlight) ? null : highlight;
}

/**
 * Report warnings meant for developers, as a sentence for Technical details (#548). The report
 * keeps the line as it returns it to every client; Studio moves it out of Warnings, which are for
 * the person reading the results. Returns null for a warning that stays in Warnings.
 */
export function developerWarning(warning: string): string | null {
  // The run row's commit is the placeholder "local" when the worker passed none: the run did not
  // come from a checkout, the revision just wasn't recorded (#862, the Architect's words).
  if (/^git_commit is local\b/.test(warning)) {
    return "The code version this run used wasn't recorded, so the run can't be tied to an exact build.";
  }
  return null;
}

/** Plain names for the report's provenance keys (#552); an unknown key reads with spaces. */
const PROVENANCE_NAMES: Record<string, string> = {
  git_commit: "Code commit",
  git_branch: "Code branch",
  image: "Runtime image",
  ir_schema_version: "Strategy schema version",
  ir_content_hash: "Strategy revision",
  strategy_lineage: "Strategy lineage",
};

export function provenanceName(key: string): string {
  const name = PROVENANCE_NAMES[key];
  if (name) return name;
  const spaced = key.replace(/_/g, " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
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
