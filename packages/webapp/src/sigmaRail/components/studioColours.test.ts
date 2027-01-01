import { readdirSync, readFileSync } from "fs";
import { join, relative } from "path";

/** The colour rules of #1691, read from Studio's source: one heading colour, and shared signal colours. */
const ROOT = join(__dirname, "..");

const sources = (folder: string): string[] =>
  readdirSync(folder, { withFileTypes: true }).flatMap((entry) => {
    const path = join(folder, entry.name);
    if (entry.isDirectory()) return ["stories", "__tests__"].includes(entry.name) ? [] : sources(path);
    return /\.tsx?$/.test(entry.name) && !/\.(test|stories)\.tsx?$/.test(entry.name) ? [path] : [];
  });

const FILES = sources(ROOT).map((path) => ({ name: relative(ROOT, path), text: readFileSync(path, "utf-8") }));

/** Where a raw green, red or amber names a series, a side, a flag or a kind of rule, never good or bad. */
const IDENTITY_COLOURS = [
  "components/BacktestView.tsx", // buy and sell sides
  "components/EnsembleAssemblerCanvas.tsx", // the risk slot
  "components/LiveLogDrawer.tsx", // line kinds on the log's own dark surface
  "components/MultiEquityCurveChart.tsx", // series
  "components/MultiRunCompareView.tsx", // series
  "components/TradeCandlestickModal.tsx", // buy and sell sides
  "components/stockSnapshot/TrendPanel.tsx", // series
  "components/strategy/StageBlock.tsx", // kinds of stage, and "and"/"or"
  "components/workbench/BookmarkButton.tsx", // the star
  "components/workbench/PortfolioExposurePanel.tsx", // the cash series
  "components/workbench/StockChartEngine.tsx", // the screen's date
  "components/workbench/UniverseTreeEditor.tsx", // "and", "or" and "not"
  "components/workbench/WatchlistSidebar.tsx", // colour flags
  "components/workbench/WatchlistsView.tsx", // colour flags
  "components/workbench/sectorColors.ts", // sectors
];

// The Market page is being rewritten on these names in its own change.
const studio = FILES.filter(({ name }) => !name.startsWith("market/") && name !== "components/workbench/MarketView.tsx");

const RAW = /-(emerald|green|lime|rose|red|amber|yellow|orange)-\d/;

it("says good, bad and warning only with the shared colours", () => {
  const raw = studio.filter(({ text }) => RAW.test(text));
  expect(raw.map(({ name }) => name).sort()).toEqual([...IDENTITY_COLOURS].sort());
});

it.each(["webapp-core", "webapp-backup"])("says good, bad and warning only with the shared colours in %s", (library) => {
  const src = join(ROOT, "../../../webapp-libs", library, "src");
  const raw = sources(src).filter((path) => RAW.test(readFileSync(path, "utf-8")));
  expect(raw.map((path) => relative(src, path))).toEqual([]);
});

const HEADING = /<(?:h[1-6]|DialogTitle|AlertDialogTitle|CardTitle)\b(?:[^>"{]|"[^"]*"|\{(?:[^{}]|\{[^{}]*\})*\})*>/g;
const headings = studio.flatMap(({ name, text }) => (text.match(HEADING) ?? []).map((tag) => `${name}: ${tag}`));

it("gives every heading the heading colour", () => {
  expect(headings.length).toBeGreaterThan(100);
  const other = /(?<![\w:-])text-(ink|ink-muted|ink-faint|foreground|muted-foreground|accent|warn|danger|caution|negative|positive)(?![\w-])/;
  expect(headings.filter((tag) => other.test(tag))).toEqual([]);
});

it("sets every heading semibold and at 12 px or more", () => {
  const sized = (tag: string) => [...tag.matchAll(/text-\[(\d+(?:\.\d+)?)px\]/g)].some(([, px]) => Number(px) < 12);
  expect(headings.filter((tag) => sized(tag) || /font-(normal|medium|bold|extrabold)\b/.test(tag))).toEqual([]);
});

it("keeps muted text at its full strength", () => {
  const faded = studio.filter(({ text }) => /text-(ink-muted|ink-faint|muted-foreground)\/\d/.test(text));
  expect(faded.map(({ name }) => name)).toEqual([]);
});
