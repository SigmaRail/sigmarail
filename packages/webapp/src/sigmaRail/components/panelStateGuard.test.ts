import { readdirSync, readFileSync, statSync } from "fs";
import { join, relative } from "path";

/**
 * #1000: a loading state says what is loading. A bare "Loading…" and a grey `animate-pulse` block
 * belong in PanelState only. The files below still have one; each migration step removes its
 * files from this list, and the list ends empty. The test fails both when a new file gains one
 * and when a listed file no longer has one, so the list only shrinks.
 */
const NOT_YET_MIGRATED = [
  "App.tsx",
  "components/ActiveBacktestBanner.tsx",
  "components/AlphaMembershipProbe.tsx",
  "components/BacktestView.tsx",
  "components/DataTable.tsx",
  "components/LeftRail.tsx",
  "components/MonitorView.tsx",
  "components/OptimizerRunInspector.tsx",
  "components/PromotePanel.tsx",
  "components/RunFilterBar.tsx",
  "components/strategyV3/V3UniverseResults.tsx",
  "components/workbench/FieldEvaluatorDrawer.tsx",
  "components/workbench/InlineScreenerPanel.tsx",
  "components/workbench/MiniSparklineCard.tsx",
  "components/workbench/StockChartEngine.tsx",
  "components/workbench/StockIntrospectionPanel.tsx",
  "components/workbench/TextFormulaInput.tsx",
  "components/workbench/UniverseSlotCard.tsx",
];

const ROOT = join(__dirname, "..");
const BARE = /["'>`]\s*Loading…\s*["'<`]|animate-pulse/;

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "stories" ? [] : sources(path);
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : [];
  });
}

it("keeps bare Loading… and grey pulse blocks to the files not yet migrated (#1000)", () => {
  const found = sources(ROOT)
    .filter((path) => !path.endsWith("PanelState.tsx") && BARE.test(readFileSync(path, "utf8")))
    .map((path) => relative(ROOT, path))
    .sort();
  expect(found).toEqual([...NOT_YET_MIGRATED].sort());
});
