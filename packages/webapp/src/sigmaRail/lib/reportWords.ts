import type { BacktestSection } from "../routes";

/**
 * A backtest report highlight as Studio shows it (#536, #552). The report keeps
 * "Model ir_id: <id>" as it returns it to every client, MCP included; Studio names the strategy
 * by its title instead, and leaves the line out when the title isn't known or is the id itself (the id is under the
 * run header's Details). Returns null for a line not to show.
 */
/**
 * The served highlights that repeat a measure the Metrics grid shows, by their served name.
 * The grid writes each in the measures table's form (#1003), so these lines are left out
 * rather than show the same value twice in two forms.
 */
const GRID_MEASURE_LINES = /^(Total return|Sharpe|Max drawdown|Orders):/;

export function highlightWords(highlight: string, strategyTitle?: string | null): string | null {
  if (GRID_MEASURE_LINES.test(highlight)) return null;
  const id = /^Model ir_id:\s*(.*)$/.exec(highlight);
  if (id) {
    // A strategy saved without a title is served with its id as the title: that is still an id.
    const title = strategyTitle?.trim();
    return title && title !== id[1]!.trim() ? `Strategy: ${title}` : null;
  }
  return highlight;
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
