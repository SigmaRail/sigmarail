import type { WorkbenchTab } from "./types";

/**
 * Canonical path segments for each workbench tab.
 * User-facing names are used (not internal ids): compose -> /strategies, runs -> /backtests.
 */
export const TAB_PATHS: Record<WorkbenchTab, string> = {
  screens: "/screens",
  charts: "/charts",
  watchlists: "/watchlists",
  compose: "/strategies",
  runs: "/backtests",
  optimize: "/optimize",
  deploy: "/deploy",
  // Dashboard took over the Monitor page; the tab keeps its id, and the old address still opens it.
  monitor: "/dashboard",
  accounts: "/accounts",
  market: "/market",
};

const SEGMENT_TO_TAB: Record<string, WorkbenchTab> = {
  screens: "screens",
  charts: "charts",
  // Ticker workspace: /stock/NVDA/chart is the canonical charts URL (see stockFromPath).
  stock: "charts",
  watchlists: "watchlists",
  strategies: "compose",
  backtests: "runs",
  optimize: "optimize",
  deploy: "deploy",
  dashboard: "monitor",
  accounts: "accounts",
  monitor: "monitor",
  market: "market",
};

/** The first path segment of each Studio page; the app routes these under the language. */
export const STUDIO_PAGE_SEGMENTS: readonly string[] = Object.keys(SEGMENT_TO_TAB);
const STUDIO_PAGES = new Set(STUDIO_PAGE_SEGMENTS);

/**
 * The path's segments after the language. Any first segment that is not a Studio page sits
 * where the language goes, so it is dropped: a language the locales API adds is read the same
 * as a built-in one, and `/false/strategies` still reads as the strategy editor (#1087).
 */
function routeSegments(pathname: string): string[] {
  const segments = pathname.split("/").filter(Boolean);
  if (segments[0] && !STUDIO_PAGES.has(segments[0])) segments.shift();
  return segments;
}

/** Where an address that has moved now lives; null for every other address. Monitor became Dashboard. */
export function movedPath(pathname: string): string | null {
  return routeSegments(pathname)[0] === "monitor" ? TAB_PATHS.monitor : null;
}

/** Map a URL pathname back to the active workbench tab (defaults to screens). */
export function tabForPath(pathname: string): WorkbenchTab {
  const seg = routeSegments(pathname)[0] ?? "";
  return SEGMENT_TO_TAB[seg] ?? "screens";
}

export const BACKTEST_SECTIONS = ["overview", "trades", "attribution", "scrubber", "universe", "alpha", "portfolio", "risk", "execution"] as const;
export type BacktestSection = (typeof BACKTEST_SECTIONS)[number];

/** The Market page's tabs, in reading order; each has its own address. */
export const MARKET_SECTIONS = ["overview", "breadth", "rotation", "leaders"] as const;
export type MarketSection = (typeof MARKET_SECTIONS)[number];

/** The Market tab an address names; /market, or an unknown tab, is the overview. */
export function marketSectionFromPath(pathname: string): MarketSection {
  const [page, section] = routeSegments(pathname);
  return page === "market" ? (MARKET_SECTIONS.find((id) => id === section) ?? "overview") : "overview";
}

export const marketPath = (section: MarketSection): string => (section === "overview" ? "/market" : `/market/${section}`);

/** Parse /backtests/:runId/:section into its parts (section defaults to overview). */
export function backtestRunFromPath(pathname: string): {
  runId: string | null;
  section: BacktestSection;
} {
  const segs = routeSegments(pathname);
  if (segs[0] !== "backtests" || !segs[1]) {
    return { runId: null, section: "overview" };
  }
  const raw = segs[2] ?? "overview";
  const section: BacktestSection = (BACKTEST_SECTIONS as readonly string[]).includes(raw)
    ? (raw as BacktestSection)
    : "overview";
  return { runId: segs[1], section };
}

/** Build a canonical backtest run URL. */
export function backtestRunPath(runId: string, section: BacktestSection = "overview"): string {
  return `/backtests/${runId}/${section}`;
}

/** Ticker workspace sections. `chart` is the default; add a name here to expose a new one. */
export const STOCK_SECTIONS = ["chart"] as const;
export type StockSection = (typeof STOCK_SECTIONS)[number];

/** Parse `/stock/:ticker/:section` — bare `/stock` returns a null ticker (section defaults to chart). */
export function stockFromPath(pathname: string): {
  ticker: string | null;
  section: StockSection;
} {
  const segs = routeSegments(pathname);
  if (segs[0] !== "stock" || !segs[1]) return { ticker: null, section: "chart" };
  let raw = segs[1];
  try {
    raw = decodeURIComponent(raw);
  } catch {
    // keep the raw segment when it is not valid percent-encoding
  }
  const requested = segs[2] ?? "chart";
  const section: StockSection = (STOCK_SECTIONS as readonly string[]).includes(requested)
    ? (requested as StockSection)
    : "chart";
  return { ticker: raw.trim().toUpperCase(), section };
}

/** Build a canonical ticker workspace URL: `/stock/NVDA/chart`. */
export function stockPath(ticker: string, section: StockSection = "chart"): string {
  return `/stock/${encodeURIComponent(ticker.trim().toUpperCase())}/${section}`;
}

/** Parse `/strategies/:irId` — bare `/strategies` returns null (untitled draft). */
export function strategyIrIdFromPath(pathname: string): string | null {
  const segs = routeSegments(pathname);
  if (segs[0] !== "strategies" || !segs[1]) return null;
  try {
    return decodeURIComponent(segs[1]);
  } catch {
    return segs[1];
  }
}

/** Build `/strategies` or `/strategies/:irId`. */
export function strategyPath(irId?: string | null): string {
  const id = (irId || "").trim();
  return id ? `/strategies/${encodeURIComponent(id)}` : "/strategies";
}

/**
 * Where a chart was opened from (issue #473): a saved screen, or a strategy at one saved
 * revision. Carried in the chart address as `from=screen:<id>` or `from=strategy:<id>@<revision>`.
 */
export type ChartOrigin =
  | { kind: "screen"; id: string }
  | { kind: "strategy"; id: string; revision: string | null };

/** The `from=` value for an origin. */
export function formatChartOrigin(origin: ChartOrigin): string {
  if (origin.kind === "screen") return `screen:${origin.id}`;
  return origin.revision ? `strategy:${origin.id}@${origin.revision}` : `strategy:${origin.id}`;
}

/** Read a `from=` value; null when it is absent or not one Studio writes. */
export function parseChartOrigin(value: string | null | undefined): ChartOrigin | null {
  const raw = (value ?? "").trim();
  const match = /^(screen|strategy):(.+)$/.exec(raw);
  if (!match) return null;
  const [, kind, rest] = match;
  if (kind === "screen") return rest ? { kind: "screen", id: rest } : null;
  const at = rest!.lastIndexOf("@");
  const id = at > 0 ? rest!.slice(0, at) : rest!;
  const revision = at > 0 ? rest!.slice(at + 1) || null : null;
  return id ? { kind: "strategy", id, revision } : null;
}

/** A chart address: `/stock/NVDA/chart?as_of=2026-12-04&from=strategy:<id>@<revision>`. */
export function stockChartPath(ticker: string, opts: { asOf?: string | null; from?: ChartOrigin | null } = {}): string {
  const params = new URLSearchParams();
  if (opts.asOf) params.set("as_of", opts.asOf);
  if (opts.from) params.set("from", formatChartOrigin(opts.from));
  const search = params.toString();
  return search ? `${stockPath(ticker)}?${search}` : stockPath(ticker);
}

/**
 * The chart tab's search for the screener date `asOf` (issue #473): only `as_of` and `from`
 * belong there. Today's date is left out of a plain chart address, so it follows the latest
 * data. A link that names its origin keeps its date even when that is today: it is pinned, and
 * the same address has to show the same thing later (#514).
 */
export function chartSearch(search: string, asOf: string | null | undefined, today: string): string {
  const params = new URLSearchParams(search);
  for (const key of ["ticker", "template", "preset", "screen", "filters", "view", "universe", "deprecated", "q", "charts"]) {
    params.delete(key);
  }
  const pinned = parseChartOrigin(params.get("from")) !== null;
  if (asOf && (asOf !== today || pinned)) params.set("as_of", asOf);
  else params.delete("as_of");
  return params.toString();
}

/**
 * The revision a `from=strategy:` link names: the saved document's content hash, shortened.
 * It pins the link to one saved version, so the same address shows the same thing later.
 */
export function strategyRevision(contentHash: string | null | undefined): string | null {
  const hash = (contentHash ?? "").trim();
  return hash ? hash.slice(0, 12) : null;
}
