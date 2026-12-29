/**
 * Studio's own tab strip in the installed app (issue #475). Shown only in display-mode
 * standalone: a regular browser tab, and display-mode tabbed (where the browser draws tabs),
 * render the app exactly as before.
 *
 * A tab is a Studio address. Switching is a route change on the existing router. Tabs used
 * recently stay rendered but hidden with React's <Activity>, each with its own location, so
 * scroll position and selections survive; the shared TanStack Query cache makes switching
 * back instant. Open tabs are kept in local storage and reopen on relaunch.
 */
import { useQuery } from "@tanstack/react-query";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@sb/webapp-core/components/ui/dialog";
import {
  Activity as ActivityIcon,
  BarChart3,
  Bookmark,
  Globe,
  LineChart,
  Plus,
  Rocket,
  Search,
  Sliders,
  Wallet,
  X,
  Zap,
  type LucideIcon,
} from "lucide-react";
import {
  Activity,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { NavigationType, UNSAFE_LocationContext, useLocation, useNavigate, useNavigationType } from "react-router-dom";
import { fetchBacktestSpecDetail } from "../api/backtests";
import { fetchSavedScreens } from "../api/screens";
import { cn } from "../lib/utils";
import { TAB_PATHS, strategyIrIdFromPath } from "../routes";
import type { WorkbenchTab } from "../types";
import { useLocaleHref } from "../components/TickerLink";
import {
  closeTab,
  describeTab,
  followAddress,
  keptAlive,
  loadTabs,
  newTabId,
  openTab,
  saveTabs,
  selectTab,
  tabTitle,
  type StudioTab,
  type StudioTabsState,
} from "./tabModel";
import { StudioTabsContext, type OpenStudioTab } from "./studioTabsContext";

const STANDALONE = "(display-mode: standalone)";
const NARROW = "(max-width: 767px)";

function useMediaMatch(query: string): boolean {
  const get = () => typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia(query).matches;
  const [matches, setMatches] = useState(get);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const list = window.matchMedia(query);
    const onChange = () => setMatches(list.matches);
    onChange();
    list.addEventListener?.("change", onChange);
    return () => list.removeEventListener?.("change", onChange);
  }, [query]);
  return matches;
}

/** True in the installed app's own window (not a browser tab, not display-mode tabbed). */
export function useStandaloneDisplay(): boolean {
  return useMediaMatch(STANDALONE);
}

const SECTION_ICONS: Record<WorkbenchTab, LucideIcon> = {
  screens: Search,
  charts: LineChart,
  watchlists: Bookmark,
  market: Globe,
  compose: Sliders,
  runs: BarChart3,
  optimize: Zap,
  deploy: Rocket,
  monitor: ActivityIcon,
  accounts: Wallet,
};

const scrollRoot = () => document.querySelector<HTMLElement>("[data-workbench-scroll-root]");

function pathOf(location: { pathname: string; search: string }): string {
  return `${location.pathname}${location.search}`;
}

function splitPath(path: string): { pathname: string; search: string } {
  const q = path.indexOf("?");
  return q >= 0 ? { pathname: path.slice(0, q), search: path.slice(q) } : { pathname: path, search: "" };
}

/** The Studio landing page a launch opens (`/en/screens` with no query). */
function isLanding(path: string): boolean {
  return /^(\/[a-z]{2})?\/screens\/?$/.test(path);
}

/** "NVDA · from RS leaders": names come from the same cached queries the chart banner uses. */
export function useTabTitle(path: string): { title: string; section: WorkbenchTab } {
  const description = useMemo(() => describeTab(path), [path]);
  const origin = description.origin;
  const strategyId = origin?.kind === "strategy" ? origin.id : strategyIrIdFromPath(splitPath(path).pathname);
  const strategy = useQuery({
    queryKey: ["chart-origin-strategy", strategyId],
    queryFn: () => fetchBacktestSpecDetail(strategyId as string),
    enabled: Boolean(strategyId),
    staleTime: 60_000,
  });
  const screens = useQuery({ queryKey: ["saved-screens"], queryFn: fetchSavedScreens, enabled: origin?.kind === "screen" });
  let title: string;
  if (origin?.kind === "strategy") title = tabTitle(description, strategy.data?.title ?? null);
  else if (origin?.kind === "screen") {
    const screen = screens.data?.screens.find((s) => String(s.id) === origin.id);
    title = tabTitle(description, screen?.name ?? null);
  } else if (strategyId && strategy.data?.title) title = strategy.data.title;
  else title = tabTitle(description);
  return { title, section: description.section };
}

function TabButton({
  tab,
  index,
  active,
  onSelect,
  onClose,
}: {
  tab: StudioTab;
  index: number;
  active: boolean;
  onSelect: () => void;
  onClose: () => void;
}) {
  const { title, section } = useTabTitle(tab.path);
  const Icon = SECTION_ICONS[section];
  return (
    <div
      role="presentation"
      className={cn(
        "group flex min-w-0 max-w-[220px] shrink items-center rounded-t-md border border-b-0 text-[12px]",
        active ? "border-line bg-surface-raised text-ink" : "border-transparent text-ink-muted hover:bg-surface/60",
      )}
    >
      <button
        type="button"
        role="tab"
        aria-selected={active}
        title={index < 9 ? `${title} (⌥${index + 1})` : title}
        onClick={onSelect}
        onAuxClick={(event) => {
          if (event.button === 1) {
            event.preventDefault();
            onClose();
          }
        }}
        className="flex min-w-0 flex-1 items-center gap-1.5 py-1 pl-2.5 pr-1"
      >
        <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span className="truncate">{title}</span>
      </button>
      <button
        type="button"
        aria-label={`Close ${title}`}
        title="Close tab (⌥W)"
        onClick={onClose}
        className="mr-1 rounded p-0.5 opacity-60 hover:bg-surface-sunk hover:opacity-100"
      >
        <X className="h-3 w-3" aria-hidden="true" />
      </button>
    </div>
  );
}

function RecentRow({ tab, active, onSelect, onClose }: { tab: StudioTab; active: boolean; onSelect: () => void; onClose: () => void }) {
  const { title, section } = useTabTitle(tab.path);
  const Icon = SECTION_ICONS[section];
  return (
    <li className={cn("flex items-center gap-2 rounded-md px-2 py-2", active && "bg-accent-soft")}>
      <button type="button" onClick={onSelect} aria-current={active ? "page" : undefined} className="flex min-w-0 flex-1 items-center gap-2 text-left text-sm">
        <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
        <span className="truncate">{title}</span>
      </button>
      <button type="button" aria-label={`Close ${title}`} onClick={onClose} className="rounded p-1 text-ink-muted hover:text-ink">
        <X className="h-4 w-4" aria-hidden="true" />
      </button>
    </li>
  );
}

function isEditable(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el) return false;
  return el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName);
}

/**
 * One tab's app. It reads the router's location only while it is the active tab and the address
 * has caught up with it; otherwise it sees its own address, so a hidden tab keeps its page and a
 * tab being switched to never renders, or runs effects, against the previous tab's address.
 */
function TabFrame({ tab, active, live, children }: { tab: StudioTab; active: boolean; live: boolean; children: ReactNode }) {
  const real = useContext(UNSAFE_LocationContext);
  const own = useMemo(() => {
    const { pathname, search } = splitPath(tab.path);
    return {
      location: { pathname, search, hash: "", state: null, key: tab.id },
      navigationType: NavigationType.Pop,
    };
  }, [tab.id, tab.path]);
  return (
    <Activity mode={active ? "visible" : "hidden"}>
      <UNSAFE_LocationContext.Provider value={active && live ? real : own}>{children}</UNSAFE_LocationContext.Provider>
    </Activity>
  );
}

/**
 * Renders `render()` once per kept-alive tab in the installed app, or once as before in a
 * regular browser.
 */
export function StudioTabsHost({ render }: { render: () => ReactNode }) {
  const standalone = useStandaloneDisplay();
  if (!standalone) return <>{render()}</>;
  return <StandaloneTabs render={render} />;
}

function StandaloneTabs({ render }: { render: () => ReactNode }) {
  const location = useLocation();
  const navigationType = useNavigationType();
  const navigate = useNavigate();
  const localeHref = useLocaleHref();
  const narrow = useMediaMatch(NARROW);
  const current = pathOf(location);

  const [state, setState] = useState<StudioTabsState>(() => {
    const saved = loadTabs(typeof window !== "undefined" ? window.localStorage : undefined);
    if (saved.tabs.length === 0) return openTab(saved, current);
    // A relaunch opens the landing page: go back to the tab that was active instead.
    if (isLanding(current) && saved.activeId) return saved;
    const match = saved.tabs.find((t) => t.path === current);
    if (match) return selectTab(saved, match.id);
    return openTab(saved, current);
  });
  const [recentOpen, setRecentOpen] = useState(false);
  const recent = useRef<string[]>([]);
  const scrolls = useRef(new Map<string, number>());
  const active = state.tabs.find((t) => t.id === state.activeId) ?? null;
  // A switch changes the active tab at once but the router applies the new address later (in a
  // transition). Until it does, the active tab is shown at its own address. `stale` lists the
  // targets of switches overtaken by a later one, whose addresses may still land first.
  const [switchTo, setSwitchTo] = useState<{ target: string; stale: string[] } | null>(() =>
    active && active.path !== current ? { target: active.path, stale: [] } : null,
  );
  const switching = switchTo !== null;
  // The last navigation seen (by key, so a replace to the same address counts), noticed during
  // render rather than one effect later.
  const [seen, setSeen] = useState(location.key);
  if (seen !== location.key) {
    setSeen(location.key);
    if (switchTo && current !== switchTo.target && switchTo.stale.includes(current)) {
      // An overtaken switch's address: keep waiting for the latest one.
    } else {
      setSwitchTo(null);
      const other = state.tabs.find((t) => t.id !== state.activeId && t.path === current);
      if (!switchTo && navigationType === NavigationType.Pop && other && active?.path !== current) {
        // Back or forward to an address another tab shows: go to that tab, don't overwrite this one.
        const root = scrollRoot();
        if (root && state.activeId) scrolls.current.set(state.activeId, root.scrollTop);
        setState((s) => selectTab(s, other.id));
      } else {
        // A navigation inside the tab, the switch's address landing, or the app rewriting it.
        setState((s) => followAddress(s, current));
      }
    }
  }

  // On relaunch, bring the address to the restored active tab.
  useEffect(() => {
    if (active && active.path !== current) navigate(active.path, { replace: true });
    // Only on mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    saveTabs(window.localStorage, state);
    if (state.activeId) recent.current = [state.activeId, ...recent.current.filter((id) => id !== state.activeId)];
  }, [state]);

  // Each tab keeps its own place on the page's scroll container.
  // Applied when the tab is revealed and again once the address has caught up with it.
  useLayoutEffect(() => {
    if (!state.activeId) return;
    const root = scrollRoot();
    const top = scrolls.current.get(state.activeId);
    if (root) root.scrollTop = top ?? 0;
  }, [state.activeId, switching]);

  const go = useCallback(
    (next: StudioTabsState) => {
      if (next.activeId !== state.activeId) {
        const root = scrollRoot();
        if (root && state.activeId) scrolls.current.set(state.activeId, root.scrollTop);
      }
      const target = next.tabs.find((t) => t.id === next.activeId);
      // While a switch is still under way the address may lag; send it again so the last pick wins.
      if (target && (target.path !== current || switchTo)) {
        setSwitchTo(switchTo ? { target: target.path, stale: [...switchTo.stale, switchTo.target] } : { target: target.path, stale: [] });
        navigate(target.path, { replace: target.path === current });
      }
      setState(next);
    },
    [current, navigate, state.activeId, switchTo],
  );

  const select = useCallback((id: string) => go(selectTab(state, id)), [go, state]);
  const close = useCallback(
    (id: string) => {
      const next = closeTab(state, id);
      // Closing the last tab leaves the landing page open in a fresh one.
      go(next.tabs.length ? next : openTab(next, localeHref(TAB_PATHS.screens)));
      scrolls.current.delete(id);
    },
    [go, localeHref, state],
  );
  const openNew: OpenStudioTab = useCallback(
    (path, options) => {
      const activate = options?.activate ?? true;
      const id = newTabId();
      if (activate) go(openTab(state, path, id, true));
      else setState((s) => openTab(s, path, id, false));
    },
    [go, state],
  );

  // Option-1…9 selects a tab and Option-W closes one; Command-W and Control-Tab stay the browser's.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!event.altKey || event.metaKey || event.ctrlKey || isEditable(event.target)) return;
      const digit = /^Digit([1-9])$/.exec(event.code);
      if (digit) {
        const tab = state.tabs[Number(digit[1]) - 1];
        if (tab) {
          event.preventDefault();
          select(tab.id);
        }
      } else if (event.code === "KeyW" && state.activeId) {
        event.preventDefault();
        close(state.activeId);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [close, select, state]);

  const alive = keptAlive(state, recent.current);
  const context = useMemo(() => ({ openTab: openNew }), [openNew]);

  return (
    <StudioTabsContext.Provider value={context}>
      <div className="flex flex-1 flex-col" data-testid="studio-tabs">
        {narrow ? (
          <div className="sticky top-0 z-20 flex shrink-0 items-center justify-end border-b border-line bg-surface-sunk px-2 py-1">
            <button
              type="button"
              onClick={() => setRecentOpen(true)}
              className="rounded border border-line px-2 py-0.5 text-[12px] text-ink"
            >
              Recent ({state.tabs.length})
            </button>
          </div>
        ) : (
          <div
            role="tablist"
            aria-label="Open tabs"
            className="sticky top-0 z-20 flex shrink-0 items-end gap-0.5 overflow-x-auto border-b border-line bg-surface-sunk px-2 pt-1"
          >
            {state.tabs.map((tab, index) => (
              <TabButton
                key={tab.id}
                tab={tab}
                index={index}
                active={tab.id === state.activeId}
                onSelect={() => select(tab.id)}
                onClose={() => close(tab.id)}
              />
            ))}
            <button
              type="button"
              aria-label="New tab"
              title="New tab"
              onClick={() => openNew(localeHref(TAB_PATHS.screens))}
              className="mb-1 ml-1 rounded p-1 text-ink-muted hover:bg-surface/60 hover:text-ink"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        )}
        <div className="flex flex-1 flex-col">
          {state.tabs
            .filter((tab) => alive.has(tab.id))
            .map((tab) => (
              <TabFrame key={tab.id} tab={tab} active={tab.id === state.activeId} live={!switching}>
                {render()}
              </TabFrame>
            ))}
        </div>
      </div>
      <Dialog open={narrow && recentOpen} onOpenChange={setRecentOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Recent</DialogTitle>
            <DialogDescription>Your open tabs in this window.</DialogDescription>
          </DialogHeader>
          <ul className="flex flex-col gap-1">
            {state.tabs.map((tab) => (
              <RecentRow
                key={tab.id}
                tab={tab}
                active={tab.id === state.activeId}
                onSelect={() => {
                  select(tab.id);
                  setRecentOpen(false);
                }}
                onClose={() => close(tab.id)}
              />
            ))}
          </ul>
          <button
            type="button"
            onClick={() => {
              openNew(localeHref(TAB_PATHS.screens));
              setRecentOpen(false);
            }}
            className="mt-2 flex items-center gap-1.5 self-start rounded border border-line px-2 py-1 text-sm"
          >
            <Plus className="h-4 w-4" aria-hidden="true" /> New tab
          </button>
        </DialogContent>
      </Dialog>
    </StudioTabsContext.Provider>
  );
}
