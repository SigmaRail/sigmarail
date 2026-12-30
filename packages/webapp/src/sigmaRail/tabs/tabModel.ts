/**
 * The installed app's tabs (issue #475): a tab is a Studio address. Pure functions over a
 * small state, so the strip, the shortcuts and local storage all share one model.
 */
import { parseChartOrigin, stockFromPath, strategyIrIdFromPath, tabForPath, type ChartOrigin } from "../routes";
import type { WorkbenchTab } from "../types";

export type StudioTab = {
  id: string;
  /** The address with its query, including the locale prefix: `/en/stock/NVDA/chart?as_of=…`. */
  path: string;
};

export type StudioTabsState = {
  tabs: StudioTab[];
  activeId: string | null;
};

export const STORAGE_KEY = "sigmarail.studio.tabs";
/** Most tabs open at once; opening another closes the oldest that isn't active. */
export const MAX_TABS = 9;
/** Most tabs kept rendered while hidden, so switching back keeps scroll and selection. */
export const MAX_KEPT_ALIVE = 4;

let counter = 0;
export function newTabId(): string {
  counter += 1;
  return `t${Date.now().toString(36)}${counter.toString(36)}`;
}

export const EMPTY_STATE: StudioTabsState = { tabs: [], activeId: null };

function splitPath(path: string): { pathname: string; search: string } {
  const q = path.indexOf("?");
  return q >= 0 ? { pathname: path.slice(0, q), search: path.slice(q) } : { pathname: path, search: "" };
}

/**
 * Open `path` as a new tab after the active one. It becomes active unless `activate` is
 * false, as a command-click opens a browser tab behind the current one.
 */
export function openTab(
  state: StudioTabsState,
  path: string,
  id: string = newTabId(),
  activate = true,
): StudioTabsState {
  const at = state.tabs.findIndex((t) => t.id === state.activeId);
  const tabs = [...state.tabs];
  tabs.splice(at >= 0 ? at + 1 : tabs.length, 0, { id, path });
  while (tabs.length > MAX_TABS) {
    const drop = tabs.findIndex((t) => t.id !== id && t.id !== state.activeId);
    tabs.splice(drop >= 0 ? drop : 0, 1);
  }
  const keepActive = !activate && tabs.some((t) => t.id === state.activeId);
  return { tabs, activeId: keepActive ? state.activeId : id };
}

/** Close a tab; closing the active one activates its right neighbour, else its left. */
export function closeTab(state: StudioTabsState, id: string): StudioTabsState {
  const at = state.tabs.findIndex((t) => t.id === id);
  if (at < 0) return state;
  const tabs = state.tabs.filter((t) => t.id !== id);
  if (state.activeId !== id) return { tabs, activeId: state.activeId };
  const next = tabs[at] ?? tabs[at - 1] ?? null;
  return { tabs, activeId: next?.id ?? null };
}

export function selectTab(state: StudioTabsState, id: string): StudioTabsState {
  return state.tabs.some((t) => t.id === id) ? { ...state, activeId: id } : state;
}

/** The active tab follows the address as the person moves around inside it. */
export function followAddress(state: StudioTabsState, path: string): StudioTabsState {
  if (!state.activeId) return openTab(state, path);
  const active = state.tabs.find((t) => t.id === state.activeId);
  if (!active || active.path === path) return state;
  return { ...state, tabs: state.tabs.map((t) => (t.id === state.activeId ? { ...t, path } : t)) };
}

/**
 * The tabs kept rendered while hidden: the active one plus the most recently used others,
 * at most MAX_KEPT_ALIVE in all. `recent` lists tab ids, most recent first.
 */
export function keptAlive(state: StudioTabsState, recent: string[]): Set<string> {
  const open = new Set(state.tabs.map((t) => t.id));
  const keep = new Set<string>();
  if (state.activeId) keep.add(state.activeId);
  for (const id of recent) {
    if (keep.size >= MAX_KEPT_ALIVE) break;
    if (open.has(id)) keep.add(id);
  }
  return keep;
}

export function loadTabs(storage: Pick<Storage, "getItem"> | undefined): StudioTabsState {
  try {
    const raw = storage?.getItem(STORAGE_KEY);
    if (!raw) return EMPTY_STATE;
    const parsed = JSON.parse(raw) as Partial<StudioTabsState>;
    const tabs = (parsed.tabs ?? [])
      .filter((t): t is StudioTab => typeof t?.id === "string" && typeof t?.path === "string" && t.path.startsWith("/"))
      .slice(0, MAX_TABS);
    const activeId = tabs.some((t) => t.id === parsed.activeId) ? (parsed.activeId as string) : (tabs[0]?.id ?? null);
    return { tabs, activeId };
  } catch {
    return EMPTY_STATE;
  }
}

export function saveTabs(storage: Pick<Storage, "setItem"> | undefined, state: StudioTabsState): void {
  try {
    storage?.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // The tabs still work for this session when storage is unavailable.
  }
}

/** Each page's name, as its tab and the rail say it. */
export const SECTION_NAMES: Record<WorkbenchTab, string> = {
  screens: "Screens",
  charts: "Charts",
  watchlists: "Watchlists",
  market: "Market",
  compose: "Strategies",
  runs: "Backtests",
  optimize: "Optimize",
  deploy: "Deploy",
  monitor: "Dashboard",
  accounts: "Accounts",
};

export type TabDescription = {
  section: WorkbenchTab;
  /** "NVDA", "Screens", "Strategy rs-leaders"… */
  name: string;
  /** Where a chart was opened from, for "· from …" once its name is known. */
  origin: ChartOrigin | null;
};

/** What a tab shows, from its address alone. */
export function describeTab(path: string): TabDescription {
  const { pathname, search } = splitPath(path);
  const section = tabForPath(pathname);
  const { ticker } = stockFromPath(pathname);
  if (ticker) {
    const origin = parseChartOrigin(new URLSearchParams(search).get("from"));
    return { section, name: ticker, origin };
  }
  const irId = strategyIrIdFromPath(pathname);
  if (irId) return { section, name: `Strategy ${irId}`, origin: null };
  return { section, name: SECTION_NAMES[section], origin: null };
}

/** "NVDA · from RS leaders", "NVDA · from a screen", or the plain name. */
export function tabTitle(description: TabDescription, originName?: string | null): string {
  if (!description.origin) return description.name;
  const from = originName ?? (description.origin.kind === "screen" ? "a screen" : "a strategy");
  return `${description.name} · from ${from}`;
}
