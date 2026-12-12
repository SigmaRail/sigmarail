import { readdirSync, readFileSync, statSync } from "fs";
import { join, relative } from "path";

/**
 * #1000: a loading state says what is loading. A bare "Loading…" and a grey `animate-pulse` block
 * belong in PanelState only. The files below still have one; each migration step removes its
 * files from this list, and the list ends empty. The test fails both when a new file gains one
 * and when a listed file no longer has one, so the list only shrinks.
 *
 * A pulse that shows a live status, not a loading placeholder, opts out one line at a time: the
 * element carries data-pulse="status" on the same line as its animate-pulse. The marker excuses
 * only its own line, never the file.
 */
const NOT_YET_MIGRATED = [
  "components/AlphaMembershipProbe.tsx",
  "components/BacktestView.tsx",
  "components/DataTable.tsx",
  "components/LeftRail.tsx",
  "components/MonitorView.tsx",
  "components/OptimizerRunInspector.tsx",
  "components/PromotePanel.tsx",
  "components/workbench/FieldEvaluatorDrawer.tsx",
  "components/workbench/MiniSparklineCard.tsx",
  "components/workbench/StockChartEngine.tsx",
  "components/workbench/StockIntrospectionPanel.tsx",
  "components/workbench/TextFormulaInput.tsx",
  "components/workbench/UniverseSlotCard.tsx",
];

const ROOT = join(__dirname, "..");
// A bare "Loading…" may span lines in JSX, so it is matched across the whole text.
const BARE_LOADING = /["'>`]\s*Loading…\s*["'<`]/g;
const STATUS_PULSE = 'data-pulse="status"';

/** The lines that hold a bare "Loading…" or a pulse without the status marker on that line. */
function unmigratedLines(text: string): number[] {
  const lineOf = (offset: number) => text.slice(0, offset).split("\n").length;
  const loading = [...text.matchAll(BARE_LOADING)].map((match) => lineOf(match.index! + match[0].indexOf("L")));
  const pulses = text.split("\n").flatMap((line, index) =>
    line.includes("animate-pulse") && !line.includes(STATUS_PULSE) ? [index + 1] : [],
  );
  return [...new Set([...loading, ...pulses])].sort((a, b) => a - b);
}

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "stories" ? [] : sources(path);
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : [];
  });
}

it("keeps bare Loading… and grey pulse blocks to the files not yet migrated (#1000)", () => {
  const found = sources(ROOT)
    .filter((path) => !path.endsWith("PanelState.tsx") && unmigratedLines(readFileSync(path, "utf8")).length > 0)
    .map((path) => relative(ROOT, path))
    .sort();
  expect(found).toEqual([...NOT_YET_MIGRATED].sort());
});

describe("the status-pulse marker (#1000, Architect on 151d1fbd)", () => {
  it("excuses only the pulse on its own line", () => {
    const text = [
      '<div data-pulse="status" className="h-2 animate-pulse" />',
      '<div className="h-4 w-20 animate-pulse rounded bg-muted" />',
    ].join("\n");
    expect(unmigratedLines(text)).toEqual([2]);
  });

  it("never excuses a pulse on another line, even the next one", () => {
    const text = ['<div', '  data-pulse="status"', '  className="animate-pulse"', "/>"].join("\n");
    expect(unmigratedLines(text)).toEqual([3]);
  });

  it("never excuses a bare Loading…, on one line or across lines", () => {
    expect(unmigratedLines('<p data-pulse="status">Loading…</p>')).toEqual([1]);
    expect(unmigratedLines("<p>\n  Loading…\n</p>")).toEqual([2]);
  });
});
