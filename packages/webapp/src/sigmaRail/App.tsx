import { SECTION_NAMES } from "./tabs/tabModel";
import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from "@tanstack/react-query";
import { lazy, Suspense, type ReactNode, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useCurrentTenant } from "@sb/webapp-tenants/providers/currentTenantProvider/currentTenantProvider.hook";
import { useGenerateLocalePath } from "@sb/webapp-core/hooks";
import { useLocation, useNavigate } from "react-router-dom";
import { ErrorBanner, errorText } from "./components/RequestState";
import { PanelState } from "./components/PanelState";
import { ViewLoading } from "./components/ViewLoading";
import { joinWords } from "./lib/joinWords";
import {
  SAVED_SCREENS_QUERY,
  SCREEN_FIELDS_QUERY,
  SCREEN_PRESETS_QUERY,
  SCREEN_TEMPLATES_QUERY,
  screenTemplateDetailQuery,
} from "./lib/screenCatalogQueries";
import { retryOnceUnlessUnavailable, SERVER_UNREADABLE } from "./api/httpErrors";
import {
  createSavedScreen,
  deleteSavedScreen,
  fetchTurnover,
  previewIr,
  previewScreen,
  updateSavedScreen,
} from "./api/screens";
import { AS_OF_RANGE_QUERY } from "./lib/asOfRangeQuery";
import { NameDialog } from "./components/NameDialog";
import { HistoryNavigation } from "./components/HistoryNavigation";
import { FieldPickerProvider } from "./components/workbench/FieldPickerProvider";
import { useAuthoringQuery } from "./lib/useAuthoring";
import { fetchGlossary } from "./api/glossary";
import { exampleRunThatLoads } from "./learn/exampleRun";
import { LearnProvider, useLearn } from "./learn/LearnProvider";
import { LearnSurface } from "./learn/LearnSurface";
import { learnContentFromSpec, specTeachingFromAuthoring } from "./learn/specContent";
import { EXAMPLE_WALK_STRATEGY, deployTours, exampleWalkTours } from "./learn/tours";
import { useCommonQuery } from "@sb/webapp-api-client/providers";
import { backtestRunPath, chartSearch, marketPath, marketSectionFromPath, stockChartPath, stockFromPath, type ChartOrigin, stockPath, strategyIrIdFromPath, strategyPath, movedPath, tabForPath, TAB_PATHS } from "./routes";
import { buildScreenerSearch, readScreenerState } from "./lib/screenerUrl";
import { isScreenQuery } from "./components/strategyV3/screenDocument";
import { useUnsavedDraftQuestion, type DraftAnswer } from "./components/strategyV3/useUnsavedDraftQuestion";
import { readDraft } from "./components/strategyV3/v3Draft";
import type { V3Query } from "./components/strategyV3/v3Document";
import { arrivalSelection, selectionAddress } from "./lib/screenerSelection";
import { asOfDefaultNote, defaultAsOfDate } from "./lib/asOfDefault";
import {
  applyFiltersToSpec,
  extractAppliedFilters,
} from "./lib/irFilters";
import { studioAgentBridge } from "./lib/studioAgentBridge";
import { initWebMCP } from "./lib/webmcpProvider";
import { setActiveTenantId } from "./lib/tenantRequest";
import {
  computeTurnover,
  enrichRows,
  priorDateInRange,
} from "./lib/utils";
import type {
  AppliedFilterRow,
  BacktestPrefill,
  RankedRow,
  SavedScreen,
  ScreenHandoff,
  ScreenSource,
  TurnoverResponse,
  UniverseQueryV1,
  ViewMode,
  WorkbenchTab,
} from "./types";
import { StudioTabsHost } from "./tabs/StudioTabs";

const loadBacktestView = () => import("./components/BacktestView");
const BacktestView = lazy(() => loadBacktestView().then(({ BacktestView }) => ({ default: BacktestView })));

/** Views that share one lazy component; switching between them keeps its state. */
const BACKTEST_VIEW_TABS = new Set<WorkbenchTab>(["compose", "runs", "optimize", "deploy"]);
// Tabs that open on a market date: with none in the address, the latest loaded session.
const DATED_TABS = new Set<WorkbenchTab>(["screens", "market", "monitor"]);

const MarketView = lazy(() => import("./components/workbench/MarketView").then(({ MarketView }) => ({ default: MarketView })));
const DashboardView = lazy(() => import("./components/DashboardView").then(({ DashboardView }) => ({ default: DashboardView })));
const ScreenerStudioModal = lazy(() => import("./components/workbench/ScreenerStudioModal").then(({ ScreenerStudioModal }) => ({ default: ScreenerStudioModal })));
const ScreensView = lazy(() => import("./components/workbench/ScreensView").then(({ ScreensView }) => ({ default: ScreensView })));
const StockPage = lazy(() => import("./components/stockSnapshot/StockPage").then(({ StockPage }) => ({ default: StockPage })));
const WatchlistsView = lazy(() => import("./components/workbench/WatchlistsView").then(({ WatchlistsView }) => ({ default: WatchlistsView })));

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: retryOnceUnlessUnavailable,
      refetchOnWindowFocus: false,
      staleTime: 30_000,
    },
  },
});

/**
 * There is deliberately **no default preset**. Starting on one (it used to be `minervini_tt`)
 * meant the screener opened with someone else's conditions already applied — including a
 * pre-baked `*_all_conditions_full` flag, which makes a screen unreadable and un-relaxable.
 * An empty screen is the honest starting point; presets are something you pick.
 */
const NO_PRESET = "";

/**
 * The retiring Screener Studio dialog still saves its version 1 spec. The server refuses it, since a
 * screen is a version 3 query (ADR 0113 rule 1), and stage 4 (#1144) deletes the dialog.
 */
const retiringV1Save = (spec: UniverseQueryV1) => spec as unknown as V3Query;
const PREVIEW_LIMIT = 50;
const IR_DEBOUNCE_MS = 400;
const RESULTS_GRID_CHUNK = 12;

function useDebouncedValue<T>(value: T, ms: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(value), ms);
    return () => window.clearTimeout(t);
  }, [value, ms]);
  return debounced;
}

function withLocalePath(generateLocalePath: (path: string) => string, path: string): string {
  const queryIndex = path.indexOf("?");
  const pathname = queryIndex >= 0 ? path.slice(0, queryIndex) : path;
  const search = queryIndex >= 0 ? path.slice(queryIndex) : "";
  return `${generateLocalePath(pathname.replace(/^\/+/, ""))}${search}`;
}

function TenantBoundSigmaRailApp() {
  const queryClient = useQueryClient();
  const { data: currentTenant } = useCurrentTenant();
  const previousTenantId = useRef<string | null>(null);
  const tenantId = currentTenant?.id ?? null;

  useLayoutEffect(() => {
    setActiveTenantId(tenantId);
    if (previousTenantId.current && previousTenantId.current !== tenantId) {
      void queryClient.invalidateQueries({ queryKey: ["saved-screens"] });
    }
    previousTenantId.current = tenantId;
    return () => setActiveTenantId(null);
  }, [queryClient, tenantId]);

  if (!tenantId) {
    return (
      <div className="flex h-full min-h-48 flex-col">
        <PanelState status={{ kind: "loading", what: "your organization" }} />
      </div>
    );
  }

  return (
    <LearnHost>
      <SigmaRailAppContent />
    </LearnHost>
  );
}


/**
 * Learn mode for the whole Studio (#684), remembered per user. Its topics are the Spec text the
 * server serves: slot questions and fixed behaviours, and field, action and namespace text on
 * the authoring payload (ADR 0081, 0082), and the glossary (ADR 0083). Studio adds none.
 * The example walk tour (#715 C2) keeps only the steps whose topic has served text, and ends at
 * Execution when the example strategy has no run to show. It is offered once that text and the
 * run lookup have settled, so its steps are the same on every page (#848).
 */
function LearnHost({ children }: { children: ReactNode }) {
  const { data: common } = useCommonQuery();
  // Until the common query answers, whose Learn setting this is isn't known (#712).
  const userPending = common === undefined;
  // The fragment-masked user still carries its id (commonQueryCurrentUserFragment).
  const userId = (common?.currentUser as { id?: string } | null | undefined)?.id ?? null;
  const location = useLocation();
  const navigate = useNavigate();
  const generateLocalePath = useGenerateLocalePath();
  const authoringQuery = useAuthoringQuery();
  const glossaryQuery = useQuery({ queryKey: ["sigmarail-glossary"], queryFn: fetchGlossary, staleTime: Infinity });
  // Looked up only while Learn is on: it reads a run's report.
  const [learnOn, setLearnOn] = useState(false);
  const exampleRunQuery = useQuery({
    queryKey: ["learn-example-run", EXAMPLE_WALK_STRATEGY],
    queryFn: () => exampleRunThatLoads(EXAMPLE_WALK_STRATEGY),
    // Only once the user is known, so it can't race the user query's token refresh on load.
    enabled: learnOn && Boolean(userId),
    staleTime: 5 * 60_000,
  });
  const content = useMemo(
    () =>
      learnContentFromSpec({
        ...(authoringQuery.data ? specTeachingFromAuthoring(authoringQuery.data) : {}),
        glossary: glossaryQuery.data,
      }),
    [authoringQuery.data, glossaryQuery.data],
  );
  // The walk waits for its text and its run lookup, so every page builds the same steps (#848).
  const walkSettled =
    authoringQuery.status !== "pending" &&
    glossaryQuery.status !== "pending" &&
    // With no user the run is never looked up, so there is nothing to wait for.
    (userId == null || exampleRunQuery.status !== "pending");
  const tours = useMemo(() => {
    const at = (path: string) => withLocalePath(generateLocalePath, path);
    const strategy = strategyPath(EXAMPLE_WALK_STRATEGY);
    const runId = exampleRunQuery.data;
    return [
      ...exampleWalkTours(
        {
          home: at(`${strategy}?slot=universe`),
          strategy: (tab) => at(`${strategy}?slot=${tab}`),
          results: runId ? at(backtestRunPath(runId, "overview")) : undefined,
          trades: runId ? at(backtestRunPath(runId, "trades")) : undefined,
          runForm: at(`${strategy}?slot=execution&backtest=new`),
        },
        content,
        walkSettled,
      ),
      ...deployTours(at(TAB_PATHS.deploy), content, walkSettled),
    ];
  }, [content, exampleRunQuery.data, generateLocalePath, walkSettled]);
  return (
    <LearnProvider content={content} tours={tours} userId={userId} userPending={userPending} route={`${location.pathname}${location.search}`} navigate={navigate}>
      <LearnOnReporter onChange={setLearnOn} />
      {children}
    </LearnProvider>
  );
}

/** Tells LearnHost whether Learn is on. */
function LearnOnReporter({ onChange }: { onChange: (on: boolean) => void }) {
  const enabled = Boolean(useLearn()?.enabled);
  useEffect(() => onChange(enabled), [enabled, onChange]);
  return null;
}

function SigmaRailAppContent() {
  const queryClient = useQueryClient();

  // Today's date as YYYY-MM-DD (local time)
  const todayIso = useMemo(() => {
    const d = new Date();
    const yyyy = d.getFullYear();
    const mm = String(d.getMonth() + 1).padStart(2, "0");
    const dd = String(d.getDate()).padStart(2, "0");
    return `${yyyy}-${mm}-${dd}`;
  }, []);

  // Read initial route state from URL query parameters
  const initialParams = useMemo(() => {
    const params = new URLSearchParams(window.location.search);
    const ticker = params.get("ticker") || "";
    // No as_of in the address: the date is the latest loaded session, set once the range loads.
    const date = params.get("as_of") || "";
    const presetParam = params.get("preset") || null;
    const templateParam = params.get("template") || null;
    return { ticker, date, preset: presetParam, template: templateParam, arrival: arrivalSelection(window.location.search) };
  }, []);

  const location = useLocation();
  const navigate = useNavigate();
  const generateLocalePath = useGenerateLocalePath();
  const activeTab = tabForPath(location.pathname);
  // Fetch the Strategies/Backtests code soon after start, so a rail click does not wait on it.
  useEffect(() => {
    const timer = window.setTimeout(() => void loadBacktestView().catch(() => undefined), 2_000);
    return () => window.clearTimeout(timer);
  }, []);
  const routeStrategyIrId = strategyIrIdFromPath(location.pathname);
  // The ticker lives in the path (/stock/NVDA/chart); ?ticker= stays readable for old links.
  const stock = stockFromPath(location.pathname);
  const urlState = useMemo(() => readScreenerState(location.search), [location.search]);
  const [screenerView, setScreenerView] = useState<"list" | "grid">(urlState.view ?? "list");
  const firstSyncRef = useRef(true);
  const [selectedChartTicker, setSelectedChartTicker] = useState<string>(
    stock.ticker ?? initialParams.ticker,
  );
  const [isScreenerModalOpen, setIsScreenerModalOpen] = useState(false);
  // A template the address names is the screen from the first render, so the first address sync
  // keeps `?template=` instead of rewriting the address while its definition loads (#417).
  const [source, setSource] = useState<ScreenSource>(initialParams.arrival.source);
  const [preset, setPreset] = useState<string>(NO_PRESET);
  const [templateId, setTemplateId] = useState<string | null>(initialParams.arrival.templateId);
  const [spec, setSpec] = useState<UniverseQueryV1 | null>(null);
  const { data: screensCommon } = useCommonQuery();
  // The fragment-masked user still carries its id (commonQueryCurrentUserFragment).
  const screensUserId = (screensCommon?.currentUser as { id?: string } | null | undefined)?.id ?? null;
  // An edited screen's version 3 query, carried by the address (#1142).
  const [screenQuery, setScreenQuery] = useState<V3Query | null>(urlState.query ?? null);
  // The condition charts' period the person chose on the Screener, carried by the address (#1143).
  const [screenCharts, setScreenCharts] = useState<{ start: string; end: string } | null>(urlState.charts ?? null);
  const [filterRows, setFilterRows] = useState<AppliedFilterRow[]>([]);
  const [asOf, setAsOf] = useState(initialParams.date);
  const rangeQuery = useQuery({
    ...AS_OF_RANGE_QUERY,
  });
  const datesDesc = useMemo(() => rangeQuery.data ?? [], [rangeQuery.data]);
  // The date a plain address means (#579): the latest loaded session, not the calendar day.
  const defaultAsOf = defaultAsOfDate(datesDesc, rangeQuery.isError || rangeQuery.isSuccess, todayIso);
  useEffect(() => {
    if (!asOf && defaultAsOf) setAsOf(defaultAsOf);
  }, [asOf, defaultAsOf]);
  const asOfNote = asOf ? asOfDefaultNote(asOf, datesDesc[0] ?? null, todayIso) : null;
  const [selected, setSelected] = useState<RankedRow | null>(null);
  const [viewMode, setViewMode] = useState<ViewMode>("list");
  const [gridVisibleCount, setGridVisibleCount] = useState(RESULTS_GRID_CHUNK);
  const [savedScreenId, setSavedScreenId] = useState<number | string | null>(
    null,
  );
  const [baselineSpecJson, setBaselineSpecJson] = useState("");
  // A saved screen named by the address on arrival (`?screen=<id>`), held until the saved
  // screens have loaded. Without it the first address sync, which runs before they load, wrote
  // the address without the screen and the screen never opened (#514).
  const [pendingScreenId, setPendingScreenId] = useState<string | null>(initialParams.arrival.pendingScreenId);
  // A load is not an edit: the address keeps the reference until the user changes the screen.
  // A tree in the address on arrival is an altered screen from the first render, so the address
  // keeps carrying it while the screen loads (#417). The ref lets a template that arrives later
  // see whether the screen has been altered meanwhile.
  const [screenEdited, setScreenEditedState] = useState(initialParams.arrival.edited);
  const screenEditedRef = useRef(screenEdited);
  const setScreenEdited = useCallback((edited: boolean) => {
    screenEditedRef.current = edited;
    setScreenEditedState(edited);
  }, []);
  const [saving, setSaving] = useState(false);
  const [saveFlash, setSaveFlash] = useState<string | null>(null);
  const [nameDialog, setNameDialog] = useState<null | {
    mode: "save-as" | "rename" | "save-for-backtest";
    initial: string;
    screenId?: number | string;
  }>(null);
  const nameDialogResolverRef = useRef<((value: string | null) => void) | null>(
    null,
  );
  const [backtestPrefill, setBacktestPrefill] = useState<BacktestPrefill | null>(
    null,
  );
  const [screenHandoff, setScreenHandoff] = useState<ScreenHandoff | null>(null);
  const { beforeReplacing, draftQuestion } = useUnsavedDraftQuestion();
  // A screen sent to Strategies is for that visit only: leaving Strategies drops it (#429).
  const previousTab = useRef<WorkbenchTab | null>(null);
  useEffect(() => {
    if (previousTab.current === "compose" && activeTab !== "compose") setScreenHandoff(null);
    previousTab.current = activeTab;
  }, [activeTab]);

  const flashSaved = useCallback((msg: string) => {
    setSaveFlash(msg);
    window.setTimeout(() => setSaveFlash(null), 2500);
  }, []);

  // Keep the chart tab's ticker in step with the path (deep links, back/forward).
  useEffect(() => {
    if (stock.ticker && stock.ticker !== selectedChartTicker) {
      setSelectedChartTicker(stock.ticker);
    }
  }, [stock.ticker, selectedChartTicker]);

  // A history entry drives the screener inputs back (back/forward, shared links).
  useEffect(() => {
    if (urlState.asOf && urlState.asOf !== asOf) setAsOf(urlState.asOf);
    const addressTree = Boolean(urlState.where ?? urlState.filters);
    if (urlState.template && urlState.template !== templateId) {
      // Load through the state machine so the spec + baseline come back too, not just the id.
      void selectTemplate(urlState.template);
      // The address's tree is the screen until the screener reports it, not the template's.
      if (addressTree) setSpec(null);
    } else if (urlState.preset && urlState.preset !== preset) {
      selectPreset(urlState.preset);
    }
    if (urlState.view && urlState.view !== screenerView) setScreenerView(urlState.view);
    // Back to an address without a chosen period returns the charts to the page's default.
    if (urlState.charts?.start !== screenCharts?.start || urlState.charts?.end !== screenCharts?.end) {
      setScreenCharts(urlState.charts ?? null);
    }
    // Chips present means the sharer had altered the screen: keep it that way so the
    // address keeps carrying them (and the tree shows them).
    if (addressTree) setScreenEdited(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlState.template, urlState.preset, urlState.asOf, urlState.view]);

  // Redirect bare root to the default tab.
  useEffect(() => {
    if (location.pathname === "/") {
      navigate(withLocalePath(generateLocalePath, TAB_PATHS.screens), { replace: true });
    }
  }, [location.pathname, navigate, generateLocalePath]);

  // An address that has moved (Monitor became Dashboard) opens its new one.
  useEffect(() => {
    const moved = movedPath(location.pathname);
    if (moved) navigate(withLocalePath(generateLocalePath, moved), { replace: true });
  }, [location.pathname, navigate, generateLocalePath]);

  // History entries written by the older build can carry a query as the pathname
  // (/screen=10&filters=v1…). Recover them as the screener's search instead of
  // failing to load — Back must work even for entries already in the history.
  useEffect(() => {
    const seg = location.pathname.replace(/^\/+/, "");
    if (seg.includes("=")) {
      navigate(withLocalePath(generateLocalePath, `${TAB_PATHS.screens}?${seg}`), { replace: true });
    }
  }, [location.pathname, navigate, generateLocalePath]);

  // Address as the source of truth. The screener carries its settings (reference or
  // applied chips); the chart tab carries only as_of, because the ticker lives in the
  // path (/stock/NVDA/chart). The first pass normalises with replace, later changes push
  // so back/forward walks the state changes (C: screener <-> chart).
  useEffect(() => {
    // React Router runs a navigation inside a transition: the browser address changes at
    // once, the router's location only when the transition commits. While they differ a
    // navigation is in flight, and writing the screener's address now would replace it
    // (a click on Strategies right after sign-in landed on /screens?view=list). Wait for
    // it to land; the location.pathname dependency runs this again then.
    if (window.location.pathname !== location.pathname) return;
    const path = location.pathname;
    // Compare with the router's location, which is what the target is built from.
    const current = `${location.pathname}${location.search}`;
    const replace = firstSyncRef.current;

    let target = path;
    if (activeTab === "screens") {
      // Unaltered -> the address carries the spec reference. Altered -> it carries the
      // applied filter chips (the reference stays alongside as provenance). An altered screen
      // the screener has not reported yet keeps the tree the address already carries (#417).
      const search = buildScreenerSearch(
        {
          ...selectionAddress(
            { source, preset, templateId, savedScreenId, pendingScreenId, edited: screenEdited, spec },
            urlState.where,
          ),
          ...(screenQuery ? { where: null, query: screenQuery } : {}),
          asOf,
          view: screenerView,
          charts: screenCharts,
        },
        { today: defaultAsOf ?? todayIso },
      );
      target = search ? `${path}?${search}` : path;
    } else {
      const search = chartSearch(location.search, asOf, defaultAsOf ?? todayIso);
      target = search ? `${path}?${search}` : path;
    }

    firstSyncRef.current = false;
    if (target !== current) navigate(target, { replace });
  }, [
    activeTab,
    asOf,
    todayIso,
    defaultAsOf,
    source,
    preset,
    templateId,
    savedScreenId,
    pendingScreenId,
    screenerView,
    screenCharts,
    spec,
    screenQuery,
    screenEdited,
    location.pathname,
    navigate,
    // Not location.search: a back/forward step changes it before the screener state
    // follows (the effect above), and re-running here then would push the old search.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  ]);

  const closeNameDialog = useCallback((value: string | null) => {
    const resolve = nameDialogResolverRef.current;
    nameDialogResolverRef.current = null;
    setNameDialog(null);
    resolve?.(value);
  }, []);

  const askScreenName = useCallback(
    (opts: {
      mode: "save-as" | "rename" | "save-for-backtest";
      initial: string;
      screenId?: number | string;
    }) =>
      new Promise<string | null>((resolve) => {
        nameDialogResolverRef.current = resolve;
        setNameDialog(opts);
      }),
    [],
  );

  // The screens catalog lists are for the Screens page and a screen carried into a strategy.
  // Other pages (a run report) no longer ask for them on every load (#604).
  const screenCatalogNeeded =
    activeTab === "screens" ||
    isScreenerModalOpen ||
    pendingScreenId != null ||
    urlState.screen != null ||
    savedScreenId != null ||
    templateId != null ||
    preset !== NO_PRESET;

  const presetsQuery = useQuery({
    ...SCREEN_PRESETS_QUERY,
    enabled: screenCatalogNeeded,
  });

  const templatesQuery = useQuery({
    ...SCREEN_TEMPLATES_QUERY,
    enabled: screenCatalogNeeded,
  });

  const savedScreensQuery = useQuery({
    ...SAVED_SCREENS_QUERY,
    enabled: screenCatalogNeeded,
  });

  // The screen the address named on arrival opens once the saved screens are known.
  useEffect(() => {
    // Held until the saved screens load. If they fail, the address keeps the screen while the
    // page offers Try again (#417); choosing another screen lets it go.
    if (!pendingScreenId || !savedScreensQuery.data) return;
    const found = savedScreensQuery.data.screens.find((s) => String(s.id) === pendingScreenId);
    // A tree the address carries alongside stays the screen; the saved one is its origin (#417).
    if (found && savedScreenId == null) selectSavedScreen(found, { addressTree: Boolean(urlState.where ?? urlState.filters) });
    setPendingScreenId(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingScreenId, savedScreensQuery.data]);

  // Going back/forward onto a ?screen= entry re-opens that saved screen (spec + baseline).
  useEffect(() => {
    if (!urlState.screen) return;
    if (String(savedScreenId ?? "") === urlState.screen) return;
    const found = (savedScreensQuery.data?.screens ?? []).find((s) => String(s.id) === urlState.screen);
    if (found) selectSavedScreen(found, { addressTree: Boolean(urlState.where ?? urlState.filters) });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlState.screen, savedScreensQuery.data]);

  const fieldsQuery = useQuery({
    ...SCREEN_FIELDS_QUERY,
  });

  useEffect(() => {
    const list = presetsQuery.data;
    if (!list?.length) return;
    if (preset && !list.some((p) => p.id === preset)) {
      // The selection no longer exists: clear it rather than silently jumping to whichever
      // preset happens to be first — an empty screen beats an arbitrary one.
      setPreset(NO_PRESET);
    }
  }, [presetsQuery.data, preset]);

  const liveSpec = useMemo(() => {
    if (!spec) return null;
    return applyFiltersToSpec(spec, filterRows);
  }, [spec, filterRows]);

  const liveSpecJson = useMemo(
    () => (liveSpec ? JSON.stringify(liveSpec) : ""),
    [liveSpec],
  );

  const dirty =
    source === "ir" &&
    Boolean(liveSpec) &&
    liveSpecJson !== baselineSpecJson;

  // The loaded saved screen. The screener shows it after a tab switch or from the address, names
  // it as its ticker links' origin while the query it runs is still that screen's (issues #473,
  // #514), and sends it on Use in strategy (#515).
  const loadedScreen = useMemo(() => {
    if (savedScreenId == null) return null;
    return (savedScreensQuery.data?.screens ?? []).find((s) => String(s.id) === String(savedScreenId)) ?? null;
  }, [savedScreenId, savedScreensQuery.data]);

  const debouncedSpec = useDebouncedValue(liveSpec, IR_DEBOUNCE_MS);
  const debouncedSpecKey = useMemo(
    () => (debouncedSpec ? JSON.stringify(debouncedSpec) : ""),
    [debouncedSpec],
  );

  const presetPreviewQuery = useQuery({
    queryKey: ["preview", "preset", asOf, preset, PREVIEW_LIMIT],
    queryFn: () =>
      previewScreen({ as_of: asOf, preset, limit: PREVIEW_LIMIT }),
    enabled:
      source === "preset" && Boolean(asOf && preset) && isScreenerModalOpen,
  });

  const irPreviewQuery = useQuery({
    queryKey: ["preview", "ir", asOf, debouncedSpecKey],
    queryFn: () => previewIr({ as_of: asOf, spec: debouncedSpec! }),
    enabled:
      source === "ir" &&
      Boolean(asOf && debouncedSpec) &&
      isScreenerModalOpen,
  });

  const previewQuery =
    source === "ir" ? irPreviewQuery : presetPreviewQuery;

  const priorAsOf = useMemo(
    () => (asOf ? priorDateInRange(datesDesc, asOf) : null),
    [asOf, datesDesc],
  );

  const priorPresetPreviewQuery = useQuery({
    queryKey: ["preview", "preset", priorAsOf, preset, PREVIEW_LIMIT],
    queryFn: () =>
      previewScreen({
        as_of: priorAsOf!,
        preset,
        limit: PREVIEW_LIMIT,
      }),
    enabled:
      source === "preset" &&
      Boolean(priorAsOf && preset) &&
      isScreenerModalOpen,
  });

  const priorIrPreviewQuery = useQuery({
    queryKey: ["preview", "ir", priorAsOf, debouncedSpecKey],
    queryFn: () => previewIr({ as_of: priorAsOf!, spec: debouncedSpec! }),
    enabled:
      source === "ir" &&
      Boolean(priorAsOf && debouncedSpec) &&
      isScreenerModalOpen,
  });

  const priorPreviewQuery =
    source === "ir" ? priorIrPreviewQuery : priorPresetPreviewQuery;

  const turnoverApiQuery = useQuery({
    queryKey: ["turnover", asOf, preset, PREVIEW_LIMIT],
    queryFn: () =>
      fetchTurnover({ as_of: asOf, preset, limit: PREVIEW_LIMIT }),
    enabled: source === "preset" && Boolean(asOf && preset) && isScreenerModalOpen,
  });

  const turnover: TurnoverResponse | null = useMemo(() => {
    if (source === "preset" && turnoverApiQuery.data) {
      return turnoverApiQuery.data;
    }
    if (!previewQuery.data) return null;
    if (priorAsOf && priorPreviewQuery.isLoading) return null;
    return computeTurnover(
      previewQuery.data,
      priorPreviewQuery.data ?? null,
      priorAsOf,
    );
  }, [
    source,
    turnoverApiQuery.data,
    previewQuery.data,
    priorPreviewQuery.data,
    priorPreviewQuery.isLoading,
    priorAsOf,
  ]);

  const rankedRows = useMemo(() => {
    if (!previewQuery.data) return [];
    return enrichRows(
      previewQuery.data,
      priorPreviewQuery.data ?? null,
      turnover,
    );
  }, [previewQuery.data, priorPreviewQuery.data, turnover]);

  useEffect(() => {
    setSelected(null);
  }, [asOf, preset, templateId, savedScreenId, source]);

  useEffect(() => {
    setGridVisibleCount(RESULTS_GRID_CHUNK);
  }, [asOf, preset, templateId, savedScreenId, source, debouncedSpecKey]);

  // What the screener couldn't load, said plainly, with Try again and a way to close it (issue #470).
  const bootFailures = [
    { what: "screen presets", query: presetsQuery },
    { what: "trading dates", query: rangeQuery },
    { what: "screen templates", query: templatesQuery },
  ].filter(({ query }) => query.error);
  const bootError = bootFailures.length
    ? `Couldn't load ${joinWords(bootFailures.map(({ what }) => what))}. ${errorText(bootFailures[0]!.query.error, SERVER_UNREADABLE)}`
    : null;
  const bootRetrying = bootFailures.some(({ query }) => query.isFetching);
  const retryBoot = () => {
    for (const { query } of bootFailures) void query.refetch();
  };

  const selectPreset = (id: string) => {
    wantedTemplate.current = null;
    setPendingScreenId(null);
    setScreenEdited(false);
    setSource("preset");
    setPreset(id);
    setTemplateId(null);
    setSpec(null);
    setFilterRows([]);
    setSavedScreenId(null);
    setBaselineSpecJson("");
  };

  // The template whose definition is wanted; a slower answer for an earlier one is dropped.
  const wantedTemplate = useRef<string | null>(initialParams.template);

  /**
   * Fetch a template's definition for the selected template, through the query the Screens page
   * shares (one request per page, #416). An altered screen keeps its own spec: the template only
   * sets the baseline it is compared with.
   */
  const loadTemplate = async (id: string) => {
    wantedTemplate.current = id;
    try {
      const detail = await queryClient.fetchQuery(screenTemplateDetailQuery(id));
      if (wantedTemplate.current !== id) return;
      if (!screenEditedRef.current) setSpec(detail.spec);
      // A version 3 query has no version 1 filter rows (#1142); stage 4 deletes this path.
      const { rows } = isScreenQuery(detail.spec) ? { rows: [] } : extractAppliedFilters(detail.spec.where);
      setFilterRows(rows);
      setBaselineSpecJson(
        JSON.stringify(applyFiltersToSpec(detail.spec, rows)),
      );
    } catch (err) {
      if (wantedTemplate.current !== id) return;
      console.error(err);
      if (!screenEditedRef.current) setSpec(null);
      setFilterRows([]);
      setBaselineSpecJson("");
    }
  };

  const selectTemplate = async (id: string) => {
    setPendingScreenId(null);
    setScreenEdited(false);
    setSource("ir");
    setTemplateId(id);
    setSavedScreenId(null);
    await loadTemplate(id);
  };

  /**
   * Open a saved screen. With `addressTree`, the address carries an altered tree alongside the
   * screen's reference (a shared link, or back/forward onto one): that tree stays the screen and
   * the saved one is its origin (#417).
   */
  const selectSavedScreen = (screen: SavedScreen, opts: { addressTree?: boolean } = {}) => {
    wantedTemplate.current = null;
    setScreenEdited(Boolean(opts.addressTree));
    setSource("ir");
    setTemplateId(null);
    setSavedScreenId(screen.id);
    setSpec(opts.addressTree ? null : screen.spec);
    const { rows } = isScreenQuery(screen.spec) ? { rows: [] } : extractAppliedFilters(screen.spec.where);
    setFilterRows(rows);
    setBaselineSpecJson(
      JSON.stringify(applyFiltersToSpec(screen.spec, rows)),
    );
  };

  const revertToDefaultTemplate = async () => {
    const templates = templatesQuery.data ?? [];
    const fallback =
      templates.find((t) => t.id === "minervini") ??
      templates.find((t) => t.id === "canslim") ??
      templates[0];
    if (fallback) {
      await selectTemplate(fallback.id);
    } else {
      setSource("preset");
      setSpec(null);
      setFilterRows([]);
      setSavedScreenId(null);
      setTemplateId(null);
      setBaselineSpecJson("");
    }
  };

  // Apply preset or template from URL query params on initial mount
  const bootPresetApplied = useRef(false);
  useEffect(() => {
    if (bootPresetApplied.current) return;
    bootPresetApplied.current = true;
    if (initialParams.template) {
      // Already the selected screen (see the initial state); only its definition is missing.
      void loadTemplate(initialParams.template);
    } else if (initialParams.preset) {
      // Try template first (loads full AST filter tree); fall back to preset
      const tid = initialParams.preset;
      selectTemplate(tid).catch(() => {
        selectPreset(tid);
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleRenameSaved = (screen: SavedScreen) => {
    void (async () => {
      const name = await askScreenName({
        mode: "rename",
        initial: screen.name,
        screenId: screen.id,
      });
      if (!name || name === screen.name) return;
      try {
        await updateSavedScreen(screen.id, { name });
        await queryClient.invalidateQueries({ queryKey: ["saved-screens"] });
        flashSaved(`Renamed to “${name}”`);
      } catch (err) {
        console.error(err);
        window.alert(
          err instanceof Error ? err.message : "Rename failed",
        );
      }
    })();
  };

  const handleDeleteSaved = async (screen: SavedScreen) => {
    if (
      !window.confirm(`Delete saved screen “${screen.name}”? This cannot be undone.`)
    ) {
      return;
    }
    try {
      await deleteSavedScreen(screen.id);
      await queryClient.invalidateQueries({ queryKey: ["saved-screens"] });
      if (savedScreenId === screen.id) {
        await revertToDefaultTemplate();
      }
    } catch (err) {
      console.error(err);
      window.alert(
        err instanceof Error ? err.message : "Delete failed",
      );
    }
  };

  const persistNewScreen = async (name: string) => {
    if (!liveSpec || source !== "ir") return null;
    setSaving(true);
    try {
      const created = await createSavedScreen({
        name,
        spec: retiringV1Save(liveSpec),
      });
      markSaved(created.id, liveSpec);
      await invalidateSavedScreens();
      flashSaved(`Saved “${created.name}”`);
      return created;
    } catch (err) {
      console.error(err);
      window.alert(
        err instanceof Error ? err.message : "Save failed",
      );
      return null;
    } finally {
      setSaving(false);
    }
  };

  const handleSave = async () => {
    if (!liveSpec || source !== "ir") return;
    if (savedScreenId != null) {
      setSaving(true);
      try {
        const updated = await updateSavedScreen(savedScreenId, {
          spec: retiringV1Save(liveSpec),
        });
        markSaved(updated.id, liveSpec);
        await invalidateSavedScreens();
        flashSaved(`Saved “${updated.name}”`);
      } catch (err) {
        console.error(err);
        window.alert(
          err instanceof Error ? err.message : "Save failed",
        );
      } finally {
        setSaving(false);
      }
      return;
    }
    void (async () => {
      const name = await askScreenName({
        mode: "save-as",
        initial: backtestScreenTitle ?? "Screen",
      });
      if (!name) return;
      await persistNewScreen(name);
    })();
  };

  const handleSaveAs = () => {
    if (!liveSpec || source !== "ir") return;
    void (async () => {
      const name = await askScreenName({
        mode: "save-as",
        initial: backtestScreenTitle ?? "Screen",
      });
      if (!name) return;
      await persistNewScreen(name);
    })();
  };

  const onFilterRowsChange = (rows: AppliedFilterRow[]) => {
    setFilterRows(rows);
  };

  const onSpecChange = (next: UniverseQueryV1) => {
    setSpec(next);
  };

  const markSaved = (id: number | string, savedSpec: UniverseQueryV1) => {
    setSavedScreenId(id);
    setTemplateId(null);
    setBaselineSpecJson(JSON.stringify(savedSpec));
  };

  const invalidateSavedScreens = () =>
    queryClient.invalidateQueries({ queryKey: ["saved-screens"] });

  const savedScreens = savedScreensQuery.data?.screens ?? [];
  const templates = templatesQuery.data ?? [];

  const backtestScreenTitle = useMemo(() => {
    if (savedScreenId != null) {
      return savedScreens.find((s) => s.id === savedScreenId)?.name;
    }
    if (templateId != null) {
      return templates.find((t) => t.id === templateId)?.label;
    }
    return "Custom screen";
  }, [savedScreenId, savedScreens, templateId, templates]);

  const buildBacktestPrefill = useCallback((): BacktestPrefill | null => {
    if (source === "preset" && preset) {
      const presetMeta = (presetsQuery.data ?? []).find((p) => p.id === preset);
      if (presetMeta?.backtestable === false) return null;
      return {
        universeSource: "preset",
        presetId: preset,
        title: presetMeta?.label ?? preset,
        dirty: false,
      };
    }
    if (source !== "ir" || !liveSpec) return null;
    const title = backtestScreenTitle ?? "Custom screen";
    if (savedScreenId != null && !dirty) {
      return {
        universeSource: "saved",
        savedScreenId,
        inlineSpec: liveSpec,
        title,
        dirty: false,
      };
    }
    return {
      universeSource: "inline",
      inlineSpec: liveSpec,
      savedScreenId: savedScreenId ?? undefined,
      title,
      dirty,
    };
  }, [
    source,
    preset,
    presetsQuery.data,
    liveSpec,
    savedScreenId,
    dirty,
    backtestScreenTitle,
  ]);

  useEffect(() => {
    if (activeTab !== "compose") return;
    const next = buildBacktestPrefill();
    if (!next) return;
    setBacktestPrefill((prev) => {
      const prevKey = prev ? JSON.stringify(prev) : "";
      const nextKey = JSON.stringify(next);
      return prevKey === nextKey ? prev : next;
    });
  }, [activeTab, source, liveSpecJson, preset, buildBacktestPrefill]);

  const handleTabChange = (next: WorkbenchTab) => {
    if (next === "compose") {
      const prefill = buildBacktestPrefill();
      if (prefill) setBacktestPrefill(prefill);
      // Stay on the open strategy when already composing; else untitled draft.
      const current = strategyIrIdFromPath(location.pathname);
      navigate(withLocalePath(generateLocalePath, strategyPath(current)));
      return;
    }
    navigate(withLocalePath(generateLocalePath, TAB_PATHS[next]));
  };

  /**
   * A screen becomes the Universe of a strategy draft: from Screens, or chosen on "How do you want
   * to begin?" (#431). That page knows a draft the browser couldn't store, so it asks and gives
   * the answer as `answered`; nothing asks twice.
   */
  const sendToStrategy = (query: V3Query, name: string, answered?: DraftAnswer) => {
    // The screen's query goes unchanged into the draft's Universe (ADR 0113 rule 3, #1015).
    const screenName = name || "Screen";
    const send = (draft?: ScreenHandoff["draft"]) => {
      setScreenHandoff({ id: Date.now(), query, name: screenName, draft });
      handleTabChange("compose");
    };
    // Asked here, before the page changes, so keeping the draft stays on the screen (#1359).
    const go = (answer: DraftAnswer) => send(answer === "none" ? undefined : answer);
    if (answered) go(answered);
    else beforeReplacing(readDraft(null), { from: "screen", screenName }, go);
  };

  // Keep StudioAgentBridge state in sync with active React state
  useEffect(() => {
    studioAgentBridge.updateState({
      activeTab,
      selectedTicker: selectedChartTicker,
      asOf: asOf || defaultAsOf || todayIso,
      preset,
      templateId,
      savedScreenId,
      rankedRowCount: rankedRows.length,
      dirty,
      backtestPrefill,
      liveSpec,
    });
  }, [
    activeTab,
    selectedChartTicker,
    asOf,
    todayIso,
    defaultAsOf,
    preset,
    templateId,
    savedScreenId,
    rankedRows.length,
    dirty,
    backtestPrefill,
    liveSpec,
  ]);

  // Register WebMCP action handlers bound to React state and navigation
  useEffect(() => {
    const unregNav = studioAgentBridge.registerAction("navigate", async (args: any) => {
      const route = (args.route || "").trim().toLowerCase();
      if (args.ticker) setSelectedChartTicker(args.ticker.toUpperCase());
      if (args.as_of) setAsOf(args.as_of);

      if (route === "backtests" && args.run_id) {
        const subview = args.section_view || "overview";
        navigate(withLocalePath(generateLocalePath, `/backtests/${args.run_id}/${subview}`));
      } else if (route === "strategies" && (args.ir_id || args.strategy_id)) {
        const id = args.ir_id || args.strategy_id;
        navigate(withLocalePath(generateLocalePath, `/strategies/${id}`));
      } else if (route in TAB_PATHS) {
        handleTabChange(route as WorkbenchTab);
      } else if (!route || route.includes("=") || route.startsWith("?")) {
        // A client passed a query/URL fragment instead of a tab name. Keep it as the
        // screener's search — navigating it as a path produced /screen=10&filters=…
        // and poisoned a history entry (Back landed there and failed to load).
        const search = route.replace(/^\?/, "");
        navigate(withLocalePath(generateLocalePath, search && search !== location.search.slice(1) ? `/screens?${search}` : "/screens"));
      } else {
        navigate(withLocalePath(generateLocalePath, `/${route}`));
      }
    });

    const unregSymbol = studioAgentBridge.registerAction("selectSymbol", async (args: any) => {
      setSelectedChartTicker(args.ticker);
      if (args.as_of) setAsOf(args.as_of);
      if (activeTab !== "charts") {
        handleTabChange("charts");
      }
    });

    const unregPreset = studioAgentBridge.registerAction("setPreset", async (args: any) => {
      selectPreset(args.preset_id);
      if (activeTab !== "screens") {
        handleTabChange("screens");
      }
    });

    const unregTemplate = studioAgentBridge.registerAction("setTemplate", async (args: any) => {
      const tid = (args.template_id || args.id || "").trim();
      if (tid) {
        await selectTemplate(tid);
        if (activeTab !== "screens") {
          handleTabChange("screens");
        }
      }
    });

    const unregScrub = studioAgentBridge.registerAction("scrubToDate", async (args: any) => {
      setAsOf(args.date);
    });

    // Initialize WebMCP tools and resources
    initWebMCP();

    return () => {
      unregNav();
      unregSymbol();
      unregPreset();
      unregTemplate();
      unregScrub();
    };
  }, [navigate, generateLocalePath, activeTab, selectPreset, selectTemplate, handleTabChange]);

  const handleSaveForBacktest = async (): Promise<number | string | null> => {
    if (!liveSpec || source !== "ir") return null;
    try {
      if (savedScreenId != null) {
        setSaving(true);
        const updated = await updateSavedScreen(savedScreenId, {
          spec: retiringV1Save(liveSpec),
        });
        markSaved(updated.id, liveSpec);
        await invalidateSavedScreens();
        setBacktestPrefill({
          universeSource: "saved",
          savedScreenId: updated.id,
          inlineSpec: liveSpec,
          title: backtestScreenTitle ?? updated.name,
          dirty: false,
        });
        flashSaved(`Saved “${updated.name}”`);
        return updated.id;
      }
      const prompted = await askScreenName({
        mode: "save-for-backtest",
        initial: backtestScreenTitle ?? "Screen",
      });
      if (!prompted) return null;
      const created = await persistNewScreen(prompted);
      if (!created) return null;
      setBacktestPrefill({
        universeSource: "saved",
        savedScreenId: created.id,
        inlineSpec: liveSpec,
        title: created.name,
        dirty: false,
      });
      return created.id;
    } catch (err) {
      console.error(err);
      window.alert(
        err instanceof Error ? err.message : "Save failed",
      );
      return null;
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className={activeTab === "charts" ? "flex min-h-full flex-col" : "flex h-full min-h-0 flex-col"}>
      <LearnSurface>
      {/* The selected tab's name is the page's first heading, unless the page has one of its own. */}
      <HistoryNavigation current={SECTION_NAMES[activeTab]} heading={activeTab !== "charts" && activeTab !== "compose"} />
      {draftQuestion}
      <NameDialog
        open={nameDialog != null}
        title={
          nameDialog?.mode === "rename"
            ? "Rename screen"
            : nameDialog?.mode === "save-for-backtest"
              ? "Save screen for backtest"
              : "Save screen as"
        }
        initialValue={nameDialog?.initial ?? ""}
        confirmLabel={nameDialog?.mode === "rename" ? "Rename" : "Save"}
        onCancel={() => closeNameDialog(null)}
        onConfirm={(value) => closeNameDialog(value)}
      />
      {saveFlash ? (
        <div className="border-b border-accent/30 bg-accent-soft px-4 py-1.5 text-[12px] text-ink">
          {saveFlash}
        </div>
      ) : null}

      {bootError ? (
        <ErrorBanner message={bootError} onRetry={retryBoot} retrying={bootRetrying} testId="boot-error" />
      ) : null}

      {asOfNote && DATED_TABS.has(activeTab) ? (
        <p className="px-4 py-1 text-xs text-ink-muted" data-testid="as-of-default-note">{asOfNote}</p>
      ) : null}

      <Suspense key={BACKTEST_VIEW_TABS.has(activeTab) ? "backtest" : activeTab} fallback={<ViewLoading tab={activeTab} />}>
      {DATED_TABS.has(activeTab) && !asOf ? (
        // Waits for the latest loaded session rather than asking for a day with no data (#579).
        <ViewLoading tab={activeTab} />
      ) : activeTab === "screens" ? (
        <ScreensView
          initialTemplateId={templateId || (source === "preset" ? preset : undefined)}
          initialAsOfDate={asOf}
          loadedScreen={loadedScreen}
          savedScreenPending={pendingScreenId != null}
          onNavigateToChart={(t, d, from) => {
            // Push so back/forward walks screener -> chart -> screener.
            setSelectedChartTicker(t);
            setAsOf(d);
            navigate(withLocalePath(generateLocalePath, stockChartPath(t, { asOf: d, from })));
          }}
          initialViewMode={urlState.view}
          onViewModeChange={setScreenerView}
          chartsPeriod={screenCharts}
          onChartsPeriodChange={setScreenCharts}
          // The page's own copy: a return from another tab has no q in its address.
          initialQuery={screenQuery}
          userId={screensUserId}
          onTemplateChange={(id) => {
            setScreenQuery(null);
            void selectTemplate(id);
          }}
          onSavedScreenChange={(screen) => {
            setScreenQuery(null);
            if (screen) selectSavedScreen(screen);
          }}
          onQueryChange={(query) => {
            setScreenQuery(query);
            setScreenEdited(Boolean(query));
          }}
          onAsOfChange={(date) => setAsOf(date ?? defaultAsOf ?? "")}
          onSendToStrategy={sendToStrategy}
        />
      ) : activeTab === "charts" ? (
        <StockPage
          ticker={stock.ticker || selectedChartTicker || "UBER"}
          // A plain address means this stock's own latest session, which can be before the latest loaded one.
          date={asOf && asOf !== defaultAsOf ? asOf : null}
          onTicker={(t) => navigate(withLocalePath(generateLocalePath, stockPath(t)))}
          onDate={(d) => setAsOf(d)}
        />
      ) : activeTab === "watchlists" ? (
        <WatchlistsView
          onSelectTicker={(t) => {
            setSelectedChartTicker(t);
            handleTabChange("charts");
          }}
        />
      ) : activeTab === "market" ? (
        <MarketView
          asOf={asOf}
          availableDates={datesDesc}
          onSelectDate={(d) => setAsOf(d)}
          section={marketSectionFromPath(location.pathname)}
          onSelectSection={(s) => navigate(withLocalePath(generateLocalePath, marketPath(s)))}
          onOpenStock={(t) => navigate(withLocalePath(generateLocalePath, stockChartPath(t, { asOf })))}
        />
      ) : activeTab === "monitor" || activeTab === "accounts" ? (
        <DashboardView page={activeTab === "accounts" ? "accounts" : "dashboard"} asOf={asOf} onModeChange={(m) => handleTabChange(m as WorkbenchTab)} />
      ) : (
        <BacktestView
          activeTab={activeTab}
          onTabChange={handleTabChange}
          savedScreenId={savedScreenId}
          liveSpec={liveSpec}
          backtestPrefill={backtestPrefill}
          routeStrategyIrId={routeStrategyIrId}
          screenHandoff={screenHandoff}
          onScreenHandoffDone={() => setScreenHandoff(null)}
          onStartFromScreen={sendToStrategy}
        />
      )}
      </Suspense>

      {/* Screener Studio Modal (Slot 1 Universe Laboratory) */}
      {isScreenerModalOpen ? (
        <ScreenerStudioModal
        isOpen
        onClose={() => setIsScreenerModalOpen(false)}
        onApplyToStrategy={() => {
          if (liveSpec && source === "ir") {
            void handleSaveForBacktest();
          }
          setIsScreenerModalOpen(false);
          handleTabChange("compose");
        }}
        presets={presetsQuery.data ?? []}
        templates={templatesQuery.data ?? []}
        savedScreens={savedScreensQuery.data?.screens ?? []}
        source={source}
        preset={preset}
        templateId={templateId}
        savedScreenId={savedScreenId}
        onSelectPreset={selectPreset}
        onSelectTemplate={(id) => {
          void selectTemplate(id);
        }}
        onSelectSaved={selectSavedScreen}
        onRenameSaved={(screen) => {
          void handleRenameSaved(screen);
        }}
        onDeleteSaved={(screen) => {
          void handleDeleteSaved(screen);
        }}
        rankedRows={rankedRows}
        selected={selected}
        onSelectRow={setSelected}
        loading={previewQuery.isFetching}
        viewMode={viewMode}
        onViewModeChange={setViewMode}
        gridVisibleCount={gridVisibleCount}
        onLoadMoreGrid={() => setGridVisibleCount((n) => n + RESULTS_GRID_CHUNK)}
        filterRows={filterRows}
        fields={fieldsQuery.data ?? []}
        spec={spec}
        onFilterRowsChange={onFilterRowsChange}
        onSpecChange={onSpecChange}
        previewData={previewQuery.data ?? null}
        datesDesc={datesDesc}
        asOf={asOf}
        onAsOfChange={setAsOf}
        turnover={turnover}
        turnoverLoading={
          previewQuery.isFetching ||
          priorPreviewQuery.isFetching ||
          turnoverApiQuery.isFetching
        }
        />
      ) : null}
      </LearnSurface>
    </div>
  );
}

export default function SigmaRailApplication() {
  return (
    <QueryClientProvider client={queryClient}>
      <FieldPickerProvider>
        {/* In the installed app, Studio's own tabs (#475); in a browser, the app as before. */}
        <StudioTabsHost render={() => <TenantBoundSigmaRailApp />} />
      </FieldPickerProvider>
    </QueryClientProvider>
  );
}
