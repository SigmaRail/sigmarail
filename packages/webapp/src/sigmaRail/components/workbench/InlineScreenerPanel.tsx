import { useState, useEffect, useRef, useCallback, useMemo } from "react";
import type { ChartOrigin } from "../../routes";
import { TickerLink } from "../TickerLink";
import { V3TickerQuickLook } from "../strategyV3/V3TickerQuickLook";
import { PanelState, panelStatus, UpdatingBadge, type PanelStatus } from "../PanelState";
import { screenFieldName, servedLabel } from "../../lib/servedTitle";
import { SCREEN_CONTROL_HINTS, screenCanRun } from "../../lib/screenStart";
import { useQuery } from "@tanstack/react-query";
import { UniverseTreeEditor, asGroup } from "./UniverseTreeEditor";
import { MembershipOverTime } from "./MembershipOverTime";
import { ScreenPickerDialog } from "./ScreenPickerDialog";
import { DateNavigator } from "./DateNavigator";
import { MiniSparklineCard } from "./MiniSparklineCard";
import { ScreenerFilterSummary } from "./ScreenerFilterSummary";
import { ScreenerMembershipHistory } from "./ScreenerMembershipHistory";
import { MembershipTickerInspect } from "../MembershipWorkbench";
import { useFieldPicker } from "./FieldPickerProvider";
import type { FieldPick } from "../../lib/fieldPick";
import { DataTable, type GridColumn, type SortSpec } from "../../components/DataTable";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Badge } from "@sb/webapp-core/components/ui/badge";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@sb/webapp-core/components/ui/select";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@sb/webapp-core/components/ui/dialog";
import { previewScreen, previewIr, fetchScreenSparklines } from "../../api/screens";
import { AS_OF_RANGE_QUERY } from "../../lib/asOfRangeQuery";
import { nextFilterId } from "../../lib/irFilters";
import {
  emptyGroup,
  stripIds,
  whereToAst,
  withIds,
  type UiGroup,
  type UiNode,
} from "../../lib/screenAst";
import type {
  ScreenField,
  UniverseQueryV1,
  RankedRow,
  ScreenPreset,
  SavedScreen,
  IrOperand,
  IrWhereNode,
  OrderByItemV1,
} from "../../types";

const DEFAULT_LIMIT = 50;

/** The editor's tree for a spec's `where`; always a group, so groups can be added to it. */
function treeFrom(where: unknown): UiGroup {
  return asGroup(withIds(whereToAst(where) ?? emptyGroup("all", "membership"), nextFilterId));
}

/**
 * Build a complete UniverseQueryV1 spec from the screen tree, sort terms, and limit.
 *
 * Takes the tree itself (the same node the API compiles) rather than the editor's chip
 * model, so nothing is converted on the way through and `not` / arithmetic / nesting all
 * survive an edit.
 */
function buildSpec(
  base: UniverseQueryV1 | null,
  where: IrWhereNode,
  sortBy: SortSpec[],
  limit: number
): UniverseQueryV1 {
  const existingSelect = Array.isArray(base?.select) ? [...base.select] : [
    "ticker",
    "close",
    "rs_rating",
    "technical_rating",
    "setup_quality_rating",
    "atr_14_pct",
    "industry_group_rank",
    "sector",
  ];

  // The query contract requires a deterministic order (it drives backtest chunking), so an
  // empty sort still has to name one. Default to the screener's own ranking column.
  const effectiveSort: SortSpec[] =
    sortBy.length > 0 ? sortBy : [{ field: "overall_score", direction: "desc" }];

  // Field terms must be projected so ORDER BY can reference the output alias;
  // expr terms are raw expressions (columns need not be selected).
  for (const s of effectiveSort) {
    if (s.field && !existingSelect.includes(s.field)) {
      existingSelect.push(s.field);
    }
  }

  return {
    version: 1,
    from: base?.from || "daily_screener",
    select: existingSelect,
    where,
    order_by: effectiveSort.map((s): OrderByItemV1 =>
      s.field
        ? { field: s.field, direction: s.direction }
        : { expr: s.expr as IrOperand, direction: s.direction },
    ),
    limit_per_day: limit,
  };
}

/** The query the panel shows for a spec as it loads, before any edit. */
function loadedQuerySpec(spec: UniverseQueryV1): UniverseQueryV1 {
  const sorts: SortSpec[] = (spec.order_by ?? []).map((ob) =>
    ob.field
      ? { field: ob.field, direction: (ob.direction === "asc" ? "asc" : "desc") as "asc" | "desc" }
      : { expr: ob.expr, direction: (ob.direction === "asc" ? "asc" : "desc") as "asc" | "desc" },
  );
  return buildSpec(spec, stripIds(treeFrom(spec.where)), sorts, spec.limit_per_day || DEFAULT_LIMIT);
}

/** A saved screen a ticker's chart link may name as its origin (issue #473). */
export type OriginScreen = { id: string; spec: UniverseQueryV1 };

/**
 * The origin a ticker link names: the saved screen, while the query the panel runs is the one
 * that screen loads to (#514). The stored spec and the panel's query differ in form (the panel
 * fills in a default sort, the projected sort field and a limit), so they are compared after
 * the same normalisation, never as stored.
 */
export function screenLinkOrigin(query: UniverseQueryV1, screen: OriginScreen | null | undefined): ChartOrigin | null {
  if (!screen) return null;
  return JSON.stringify(query) === JSON.stringify(loadedQuerySpec(screen.spec)) ? { kind: "screen", id: screen.id } : null;
}

function rankRows(rows: RankedRow[] | undefined): RankedRow[] {
  if (!rows) return [];
  return rows.map((r, i) => ({ ...r, rank: i + 1, priorRank: null, delta: null, deltaRank: null }));
}

interface InlineScreenerPanelProps {
  /** Initial spec (from selected preset/saved screen or inline) */
  spec: UniverseQueryV1 | null;
  /** Preset id currently active (for preset-based query path) */
  activePresetId: string | null;
  /** Active as-of date (YYYY-MM-DD) */
  asOf?: string;
  /** Available presets for the picker */
  presets: ScreenPreset[];
  /** Available saved screens for the picker */
  savedScreens: SavedScreen[];
  savedScreensLoading?: boolean;
  savedScreensError?: string | null;
  savedScreensWarning?: string | null;
  onRetrySavedScreens?: () => void;
  /** Asks for the built-in screens again after they failed to load. */
  onRetryTemplates?: () => void;
  templatesLoading?: boolean;
  templatesError?: string | null;
  /** Available fields for the filter builder */
  fields: ScreenField[];
  /** Called whenever the spec changes (filters edited, sort changed, preset loaded) */
  onSpecChange: (spec: UniverseQueryV1) => void;
  /** Called when user selects a preset */
  onSelectPreset: (id: string) => void;
  /** Called when user selects a saved screen (system template or custom) */
  onSelectSaved: (screen: SavedScreen) => void;
  /** Called when asOf changes in date navigator */
  onAsOfChange?: (date: string) => void;
  /** Called when user wants to save current spec; receives the exact live spec */
  onSaveTemplate?: (spec: UniverseQueryV1) => void;
  /** Called when user wants to send current screen AST into strategy pipeline */
  /**
   * Send the screen to Strategies. An unedited saved screen goes as it is stored (`edited`
   * false): what the screener filled in for display (a default ranking and its 50-row cap) is
   * not part of the screen, and the ranking has no version 3 field (#515).
   */
  onSendToStrategy?: (spec: UniverseQueryV1, edited: boolean) => void;
  /** True while Screens asks whether the screen can go into a strategy: the button waits (#624). */
  sendingToStrategy?: boolean;
  /** Open a result row's ticker in the dedicated chart view, naming the link's origin. */
  onOpenTicker?: (ticker: string, from: ChartOrigin | null) => void;
  /** The loaded saved screen; ticker links name it as their origin while it is unedited (#473). */
  originScreen?: OriginScreen | null;
  /** The loaded template's query as stored, when no saved screen is loaded (#534). */
  templateSpec?: UniverseQueryV1 | null;
  /** Initial results layout, from the URL (`?view=`). */
  initialViewMode?: "list" | "grid" | null;
  /** Report layout changes so the address can carry them. */
  onViewModeChange?: (mode: "list" | "grid") => void;
  /** Applied filter chips from the address (`?filters=`) — authoritative when present. */
  /** The tree carried by the address (deep link). No conversion on the way in. */
  initialWhere?: IrWhereNode | null;
  /** The loaded screen's name, shown in the toolbar (#417). */
  screenName?: string | null;
  /** What kind of screen it is: "System template", "Saved screen" or "Shared screen" (#417). */
  screenKind?: string | null;
  /**
   * The screen whose definition is still on its way. While set, the panel runs nothing (no
   * preview, no membership history) and says which screen is loading (#416).
   */
  loadingScreen?: string | null;
}

/** Where the preview query's key holds the loaded screen: its rows carry over only within one screen. */
const PREVIEW_LOAD_KEY = 1;

export function InlineScreenerPanel({
  spec,
  activePresetId,
  asOf: propAsOf,
  presets,
  savedScreens,
  savedScreensLoading = false,
  savedScreensError = null,
  savedScreensWarning = null,
  onRetrySavedScreens,
  onRetryTemplates,
  templatesLoading = false,
  templatesError = null,
  fields,
  onSpecChange,
  onSelectPreset,
  onSelectSaved,
  onAsOfChange,
  onSaveTemplate,
  onSendToStrategy,
  sendingToStrategy = false,
  onOpenTicker,
  originScreen = null,
  templateSpec = null,
  initialViewMode,
  onViewModeChange,
  initialWhere,
  screenName = null,
  screenKind = null,
  loadingScreen = null,
}: InlineScreenerPanelProps) {
  // The tree is the source of truth for the screen's conditions — the address carries the
  // same tree, so nothing is converted on the way in.
  const [whereRoot, setWhereRoot] = useState<UiGroup>(() => treeFrom(initialWhere ?? spec?.where));
  /** True once the user edits here, so the preset fast-path is not taken for edited screens. */
  const editedRef = useRef(false);
  /**
   * True while the address itself is carrying the tree (a shared link, or an edited screen).
   * When it is, the address is the source of truth — not the preview response, whose spec
   * can legitimately differ from what the user sees (a group with no conditions yet has no
   * SQL behind it), and adopting it would silently drop a group the user just added.
   */
  const addressCarriesTree = useRef(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [criteriaOpen, setCriteriaOpen] = useState(false);
  // #240: the row picked below is charted above the results (the first row until one is
  // picked); the stock review opens from the chart.
  const [selectedTicker, setSelectedTicker] = useState<string | null>(null);
  const [reviewTicker, setReviewTicker] = useState<string | null>(null);
  /** The ticker whose summary slides out: a plain ticker click opens it (#516, the owner's choice in #474). */
  const [quickTicker, setQuickTickerState] = useState<string | null>(null);
  const setQuickTicker = useCallback((ticker: string | null) => setQuickTickerState(ticker ? ticker.trim().toUpperCase() : null), []);
  const [viewMode, setViewMode] = useState<"list" | "grid">(() =>
    initialViewMode ?? "list",
  );
  useEffect(() => {
    if (initialViewMode && initialViewMode !== viewMode) setViewMode(initialViewMode);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialViewMode]);
  const [asOf, setAsOf] = useState(propAsOf || "");

  useEffect(() => {
    if (propAsOf && propAsOf !== asOf) {
      setAsOf(propAsOf);
    }
  }, [propAsOf]);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const { openPicker: openSharedPicker } = useFieldPicker();

  // Spec-level Sort & Limit — multi-term sort (field or expression)
  const specKey = JSON.stringify(spec || {});
  const [sortBy, setSortBy] = useState<SortSpec[]>(() =>
    (spec?.order_by ?? []).map((ob) =>
      ob.field
        ? { field: ob.field, direction: (ob.direction === "asc" ? "asc" : "desc") as "asc" | "desc" }
        : { expr: ob.expr, direction: (ob.direction === "asc" ? "asc" : "desc") as "asc" | "desc" },
    ),
  );
  const activeSortDir = sortBy[0]?.direction === "asc" ? "asc" : "desc";
  const activeLimit = spec?.limit_per_day || DEFAULT_LIMIT;

  // Which of the sort and the limit the screen's author chose (#520). The panel fills in a
  // default ranking (overall_score) and a 50-row cap so its own query is deterministic; once that
  // query echoes back through `spec` the defaults look chosen. So the panel remembers what it
  // reported, and only a spec from elsewhere (a template, a saved screen, the address) or the
  // user's own sort and limit changes decide what was chosen.
  const reported = useRef<string | null>(null);
  const chosen = useRef({ sort: (spec?.order_by ?? []).length > 0, limit: spec?.limit_per_day != null });
  useEffect(() => {
    if (specKey === reported.current) return;
    chosen.current = { sort: (spec?.order_by ?? []).length > 0, limit: spec?.limit_per_day != null };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [specKey]);
  const report = useCallback(
    (next: UniverseQueryV1) => {
      reported.current = JSON.stringify(next);
      onSpecChange(next);
    },
    [onSpecChange],
  );
  /** The query without the defaults the author did not choose: what the screen itself is. */
  const authoredOnly = (query: UniverseQueryV1): UniverseQueryV1 => {
    const { order_by, limit_per_day, ...rest } = query;
    return {
      ...rest,
      ...(chosen.current.sort ? { order_by } : {}),
      ...(chosen.current.limit ? { limit_per_day } : {}),
    } as UniverseQueryV1;
  };

  useEffect(() => {
    const next = (spec?.order_by ?? []).map((ob) =>
      ob.field
        ? { field: ob.field, direction: (ob.direction === "asc" ? "asc" : "desc") as "asc" | "desc" }
        : { expr: ob.expr, direction: (ob.direction === "asc" ? "asc" : "desc") as "asc" | "desc" },
    );
    setSortBy(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [specKey]);

  // Re-sync the tree when the spec changes externally (template or saved screen loaded).
  // Our own edits echo back up through `spec`, so the content we applied is remembered and
  // an echo must not reset the tree: fresh ids would remount every input and steal focus
  // mid-typing.
  const incomingWhere = useMemo(() => JSON.stringify(spec?.where ?? null), [specKey]);
  const appliedWhereRef = useRef(incomingWhere);
  // Which screen is loaded: a preset, a saved screen or a template. Edits belong to the screen
  // and incoming filter they were made on (#592); another load must not run or report them.
  const templateKey = useMemo(() => (templateSpec ? JSON.stringify(templateSpec) : ""), [templateSpec]);
  const loadKey = `${activePresetId ?? ""}|${originScreen?.id ?? ""}|${templateKey}`;
  const editMadeOn = useRef({ loadKey, incomingWhere });
  /** The screen the pending report (filters, sort or limit) was scheduled on. */
  const reportFor = useRef(loadKey);
  useEffect(() => {
    if (incomingWhere === appliedWhereRef.current) return;
    appliedWhereRef.current = incomingWhere;
    // A pending report of the previous screen's edits would overwrite the one just loaded. A late
    // echo of this screen's own earlier edit leaves a newer pending edit to be reported.
    if (debounceRef.current && reportFor.current !== loadKey) clearTimeout(debounceRef.current);
    if (addressCarriesTree.current) return; // the address wins; do not adopt the echo
    editedRef.current = false;
    setWhereRoot(treeFrom(spec?.where));
    // A load can bring the same filter text the edits started from, so a new screen re-syncs too.
  }, [incomingWhere, loadKey]);

  // Fetch available dates for the as-of picker
  const datesQuery = useQuery({
    ...AS_OF_RANGE_QUERY,
  });
  const datesDesc: string[] = datesQuery.data ?? [];
  useEffect(() => {
    if (!asOf && datesDesc.length > 0) setAsOf(datesDesc[0]);
  }, [asOf, datesDesc]);

  // Current query spec derived from the screen tree, sort terms, and limit
  const querySpec = buildSpec(spec, stripIds(whereRoot), sortBy, activeLimit);
  const querySpecKey = JSON.stringify(querySpec);
  // An empty screen nobody loaded doesn't query the whole market (#416, #554): it waits for a
  // filter, and shows the first steps instead. A loaded screen runs as it came, even with no
  // filter; once edited down to no filter it waits again. Nothing runs while the tree still lags a
  // newly loaded spec (the tree is re-synced in an effect, a render later): in that render the
  // tree is the previous one, often the empty one, which would query the whole market.
  // Edits still in flight run on the screen they were made on: the parent may not have echoed them
  // yet. Once another screen loads, they don't (#592).
  const editsStillApply =
    editedRef.current && editMadeOn.current.loadKey === loadKey && editMadeOn.current.incomingWhere === incomingWhere;
  const treeInSync = editsStillApply || Boolean(initialWhere) || incomingWhere === appliedWhereRef.current;
  const loaded = Boolean(activePresetId || originScreen || (templateSpec && spec));
  const loading = Boolean(loadingScreen);
  const canRun = !loading && treeInSync && screenCanRun(stripIds(whereRoot), loaded && !editedRef.current);
  // Another date, screen or preset gives other results: a summary left open would describe the old ones (#528).
  useEffect(() => {
    setQuickTickerState(null);
  }, [asOf, querySpecKey, activePresetId]);
  const chartOrigin = useMemo(
    () => screenLinkOrigin(querySpec, originScreen),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [querySpecKey, originScreen],
  );
  const openTicker = useCallback((ticker: string) => onOpenTicker?.(ticker, chartOrigin), [onOpenTicker, chartOrigin]);
  // The address wins when it changes (deep link, back/forward): it carries the screen.
  // Report the composed spec up so the address keeps carrying it.
  const incomingWhereProp = initialWhere ? JSON.stringify(initialWhere) : "";
  useEffect(() => {
    addressCarriesTree.current = Boolean(initialWhere);
    if (!initialWhere) return;
    // The address's screen replaces any edits still waiting to be reported (#592).
    if (debounceRef.current) clearTimeout(debounceRef.current);
    appliedWhereRef.current = incomingWhereProp;
    editedRef.current = false;
    setWhereRoot(treeFrom(initialWhere));
    report(buildSpec(spec, initialWhere, sortBy, activeLimit));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [incomingWhereProp]);

  // Propagate spec changes up with debounce
  const updateSpecAndNotify = useCallback(
    (where: IrWhereNode, sorts: SortSpec[], limit: number) => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
      reportFor.current = loadKey;
      debounceRef.current = setTimeout(() => {
        const nextSpec = buildSpec(spec, where, sorts, limit);
        report(nextSpec);
      }, 350);
    },
    [spec, report, loadKey]
  );

  const handleWhereChange = useCallback(
    (node: UiNode | null) => {
      // The editor hands back nodes that keep their ids, so untouched inputs stay mounted.
      const next = asGroup(node ?? withIds(emptyGroup("all", "membership"), nextFilterId));
      setWhereRoot(next);
      appliedWhereRef.current = JSON.stringify(stripIds(next));
      editedRef.current = true;
      editMadeOn.current = { loadKey, incomingWhere };
      updateSpecAndNotify(stripIds(next), sortBy, activeLimit);
    },
    [updateSpecAndNotify, sortBy, activeLimit, loadKey, incomingWhere]
  );

  const handleSortByChange = useCallback(
    (sorts: SortSpec[]) => {
      setSortBy(sorts);
      chosen.current = { ...chosen.current, sort: sorts.length > 0 };
      updateSpecAndNotify(stripIds(whereRoot), sorts, activeLimit);
    },
    [updateSpecAndNotify, whereRoot, activeLimit]
  );

  const handleSortDirToggle = () => {
    if (sortBy.length === 0) return;
    const nextDir = sortBy[0].direction === "desc" ? "asc" : "desc";
    handleSortByChange([{ ...sortBy[0], direction: nextDir }, ...sortBy.slice(1)]);
  };

  const handleLimitChange = (newLimit: number) => {
    chosen.current = { ...chosen.current, limit: true };
    updateSpecAndNotify(stripIds(whereRoot), sortBy, newLimit);
  };

  // Dynamically added display columns (from catalog via the shared picker).
  const [extraColumns, setExtraColumns] = useState<GridColumn<RankedRow>[]>([]);
  const handleOpenAddColumn = useCallback(() => {
    openSharedPicker({
      use: "column",
      fields,
      title: "Add Column",
      actionLabel: "Add Column",
      mode: "fields",
      onPick: (pick) => {
        if (pick.kind !== "field") return;
        const f = pick.field;
        setExtraColumns((prev) => {
          if (prev.some((c) => c.id === f.name)) return prev;
          const fmt: GridColumn<RankedRow>["format"] = /_pct$|pct_|rate|growth/.test(f.name)
            ? "pct"
            : /price|close|sma|atr|_pe$|_price|target/.test(f.name)
              ? "price"
              : ["rs_rating", "technical_rating", "setup_quality_rating", "high_growth_momentum_rating", "industry_group_rank", "stage_duration"].includes(f.name)
                ? "int"
                : undefined;
          return [
            ...prev,
            {
              id: f.name,
              // The served title, or the marked exact name; never the name alone (#1004).
              label: servedLabel(screenFieldName(fields, f.name)),
              sortable: true,
              sortField: f.name,
              removable: true,
              format: fmt,
              accessor: (r) => (r as Record<string, unknown>)[f.name] ?? null,
              cell: undefined,
              info: { name: f.name, label: servedLabel(screenFieldName(fields, f.name)), description: f.description, category: f.category },
            },
          ];
        });
      },
    });
  }, [openSharedPicker, fields]);
  const handleRemoveColumn = useCallback((columnId: string) => {
    setExtraColumns((prev) => prev.filter((c) => c.id !== columnId));
  }, []);


  // Map a pick into a sort term and apply it (replace primary).
  const handleSortPick = useCallback(
    (pick: FieldPick) => {
      let term: SortSpec | null = null;
      if (pick.kind === "field") {
        term = { field: pick.field.name, direction: "desc", label: pick.field.label };
      } else if (pick.kind === "expr" && pick.operand) {
        term = { expr: pick.operand, direction: "desc", label: pick.text };
      } else if (pick.kind === "predicate") {
        // Full predicates (with comparisons) can't be an ORDER BY key — ignore.
        return;
      }
      if (term) {
        handleSortByChange([term]);
      }
    },
    [handleSortByChange],
  );

  // Open the shared Field/Expression browser for ORDER BY.
  const handleOpenSortPicker = useCallback(() => {
    openSharedPicker({
      use: "sort",
      fields,
      title: "Sort by a field or formula",
      actionLabel: "Sort by this",
      initialFieldName: sortBy[0]?.field ?? null,
      onPick: handleSortPick,
    });
  }, [openSharedPicker, fields, sortBy, handleSortPick]);

  // Screener query — auto-runs when asOf or querySpec changes
  const previewQuery = useQuery({
    queryKey: ["inline-screener-preview", loadKey, activePresetId, asOf, querySpec],
    // While the same screen reruns (a filter, Keep top or the date changed), its last results stay
    // on screen under "Updating…" (#1000). Another screen never shows this one's rows (#416).
    placeholderData: (previous, previousQuery) => (previousQuery?.queryKey[PREVIEW_LOAD_KEY] === loadKey ? previous : undefined),
    queryFn: () => {
      if (!asOf) return null;
      if (activePresetId && !editedRef.current) {
        // Fast preset path while the screen is still exactly what the preset provided
        return previewScreen({ as_of: asOf, preset: activePresetId, limit: activeLimit });
      }
      if (querySpec) {
        return previewIr({ as_of: asOf, spec: querySpec });
      }
      return null;
    },
    enabled: canRun && Boolean(asOf) && (Boolean(activePresetId) || Boolean(querySpec)),
    staleTime: 30_000,
  });

  // Rows as returned directly from the ClickHouse screen spec query
  const rows: RankedRow[] = useMemo(() => rankRows(previewQuery.data?.rows as RankedRow[] | undefined), [previewQuery.data?.rows]);
  // The results' first-load state: one sentence for no matches, with the step that changes it (#1000).
  const resultsStatus: PanelStatus = !asOf
    ? { kind: "empty", text: "Pick a date to run the screen." }
    : // A failed run shows no rows, never an earlier run's rows under this screen's name (#418).
      panelStatus(previewQuery.isError ? { ...previewQuery, data: undefined } : previewQuery, {
        what: "this screen's results",
        waitingOn: "the server to run the screen",
        empty: () =>
          rows.length === 0
            ? { text: "No stocks matched this screen.", next: { label: "Edit the filters", onClick: () => setCriteriaOpen(true) } }
            : null,
      });
  const firstTicker = rows.length ? String(rows[0]!.ticker ?? "").trim().toUpperCase() || null : null;
  const chartTicker = selectedTicker ?? firstTicker;
  const count = previewQuery.data?.count ?? rows.length;
  const sparklineTickers = [...new Set(rows.map((row) => String(row.ticker ?? "").trim().toUpperCase()).filter(Boolean))];
  const sparklinesQuery = useQuery({
    queryKey: ["screen-sparklines", asOf, sparklineTickers],
    queryFn: () => fetchScreenSparklines(sparklineTickers, asOf),
    enabled: viewMode === "grid" && Boolean(asOf) && sparklineTickers.length > 0,
    staleTime: 600_000,
  });

  useEffect(() => {
    if (typeof window !== "undefined" && window.__STUDIO_AGENT_BRIDGE__) {
      window.__STUDIO_AGENT_BRIDGE__.updateState({
        rankedRowCount: rows.length,
        asOf,
        liveSpec: querySpec,
        preset: activePresetId || "",
        templateId: typeof spec?.name === "string" ? spec.name : null,
      });
    }
  }, [rows.length, asOf, querySpec, activePresetId, spec?.name]);

  // Columns for the reusable DataTable
  const panelColumns: GridColumn<RankedRow>[] = useMemo(() => {
    // Lookup catalog metadata per field name (feeds shared ℹ popovers)
    const fieldMeta = (name: string): GridColumn<RankedRow>["info"] => {
      const f = fields.find((x) => x.name === name || x.prefixed_name === name);
      return f
        ? {
            name: f.name,
            label: f.label,
            description: f.description,
            category: f.category_label || f.category,
            sql_expr: f.sql_expr,
          }
        : null;
    };
    return [
      {
        id: "ticker",
        label: "Ticker",
        align: "left",
        always: true,
        sortable: true,
        sticky: "left",
        sortField: "ticker",
        info: fieldMeta("ticker"),
        accessor: (r) => r.ticker,
        cell: (r) => (
          <TickerLink
            ticker={r.ticker}
            asOf={asOf}
            from={chartOrigin}
            onOpen={setQuickTicker}
            className="text-left"
            title={`${r.ticker} summary for ${asOf}; open in a new tab for the full chart`}
          />
        ),
      },
      {
        id: "close",
        label: "Price",
        align: "right",
        sortable: true,
        sortField: "close",
        info: fieldMeta("close"),
        format: "price",
        accessor: (r) => r.close ?? null,
      },
      {
        id: "rs_rating",
        label: "RS",
        align: "right",
        sortable: true,
        sortField: "rs_rating",
        info: fieldMeta("rs_rating"),
        format: "int",
        accessor: (r) => r.rs_rating ?? null,
        cell: (_r, v) => {
          const n = Number(v);
          return <span className="font-bold text-emerald-400">{Number.isFinite(n) ? Math.round(n) : "—"}</span>;
        },
      },
      {
        id: "technical_rating",
        label: "TA",
        align: "right",
        sortable: true,
        sortField: "technical_rating",
        info: fieldMeta("technical_rating"),
        format: "int",
        accessor: (r) => (r as Record<string, unknown>).technical_rating ?? null,
      },
      {
        id: "setup_quality_rating",
        label: "Setup",
        align: "right",
        sortable: true,
        sortField: "setup_quality_rating",
        info: fieldMeta("setup_quality_rating"),
        format: "int",
        accessor: (r) => (r as Record<string, unknown>).setup_quality_rating ?? null,
      },
      {
        id: "atr_14_pct",
        label: "ATR %",
        align: "right",
        sortable: true,
        sortField: "atr_14_pct",
        info: fieldMeta("atr_14_pct"),
        format: "pct",
        accessor: (r) => (r as Record<string, unknown>).atr_14_pct ?? null,
      },
      {
        id: "industry_group_rank",
        label: "Ind Rank",
        align: "right",
        sortable: true,
        sortField: "industry_group_rank",
        info: fieldMeta("industry_group_rank"),
        format: "int",
        accessor: (r) => (r as Record<string, unknown>).industry_group_rank ?? null,
      },
      {
        id: "sector",
        label: "Sector",
        align: "left",
        sortable: false,
        info: fieldMeta("sector"),
        accessor: (r) => (r as Record<string, unknown>).sector ?? null,
      },
    ];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asOf, fields, chartOrigin]);

  /**
   * What the summary slide-out shows for a result: the shown columns' values by their labels, and
   * the results' tickers in their shown order for stepping with Up and Down.
   */
  // A loaded template or saved screen that this person has since changed (#548): the strategy
  // builder names it "(edited)", and Screens says so too.
  // Judged on the whole query (filters, sort and limit), once the tree shows what was loaded or
  // what this person sent up, so a load still catching up doesn't read as an edit.
  const treeShowsSpec = incomingWhere === appliedWhereRef.current;
  const editedFrom = !treeShowsSpec
    ? null
    : originScreen
      ? chartOrigin
        ? null
        : "saved screen"
      : templateSpec && querySpecKey !== JSON.stringify(loadedQuerySpec(templateSpec))
        ? "template"
        : null;

  const quickLook = useMemo(() => {
    const columns = [...panelColumns, ...extraColumns].filter((c) => c.id !== "ticker" && c.accessor);
    // One entry per ticker, at its first row, holding that row's values (#586). A preview is one
    // date, so a ticker appears once and its place is the number on its card; stepping goes by
    // ticker, so a repeated ticker could not have a place of its own anyway.
    const byTicker = new Map<string, RankedRow>();
    for (const r of rows) {
      const key = String(r.ticker ?? "").trim().toUpperCase();
      if (key && !byTicker.has(key)) byTicker.set(key, r);
    }
    return {
      tickers: [...byTicker.keys()],
      fields: columns.map((c) => c.label),
      rowFor: (ticker: string): Record<string, unknown> | null => {
        const row = byTicker.get(ticker.trim().toUpperCase());
        return row ? Object.fromEntries(columns.map((c) => [c.label, c.accessor!(row)])) : null;
      },
    };
  }, [panelColumns, extraColumns, rows]);

  return (
    <div className="min-w-0 w-full flex flex-col bg-card text-card-foreground">
      {/* The screen's name and kind, its result count, and what can be done with it (#417). */}
      <div className="flex flex-col gap-2 border-b border-border px-3 py-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {loading ? (
            <span data-testid="screen-loading-name" className="truncate text-sm font-semibold text-ink">
              Loading {loadingScreen}…
            </span>
          ) : screenName ? (
            <>
              <span data-testid="screen-name" className="truncate text-sm font-semibold text-ink" title={screenName}>
                {screenName}
              </span>
              {screenKind ? (
                <Badge data-testid="screen-kind" variant="outline" className="shrink-0 px-1.5 py-0 text-[10px]">
                  {screenKind}
                </Badge>
              ) : null}
            </>
          ) : (
            <span data-testid="screen-name" className="truncate text-sm font-semibold text-ink-muted">
              New screen
            </span>
          )}
          <Badge variant="muted" className="shrink-0 px-2 py-0.5 text-[10px] tabular-nums">
            {loading
              ? "Loading"
              : !canRun
                ? "No filter yet"
                : previewQuery.isError && !previewQuery.isFetching
                  ? "Not run"
                  : previewQuery.isFetching && !previewQuery.data
                    ? "Loading"
                    : `${count} matches`}
          </Badge>
          <UpdatingBadge active={previewQuery.isFetching && Boolean(previewQuery.data)} />
          {editedFrom && !loading ? (
            <span data-testid="screen-edited" className="truncate text-[11px] text-ink-muted" title={`Edited from the loaded ${editedFrom}; save it to keep these changes.`}>
              Edited from the {editedFrom}, not saved
            </span>
          ) : null}
          {onSaveTemplate && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-7 px-2 text-xs"
              disabled={loading}
              onClick={() => onSaveTemplate(buildSpec(spec, stripIds(whereRoot), sortBy, activeLimit))}
            >
              Save
            </Button>
          )}
          {onSendToStrategy && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-7 px-2 text-xs"
              disabled={loading || sendingToStrategy}
              // An unedited saved screen or template goes as it is stored, not in the panel's
              // filled-in form (#515, #534).
              onClick={() =>
                chartOrigin && originScreen
                  ? onSendToStrategy(originScreen.spec, false)
                  : !originScreen && templateSpec && querySpecKey === JSON.stringify(loadedQuerySpec(templateSpec))
                    ? onSendToStrategy(templateSpec, false)
                    : onSendToStrategy(authoredOnly(querySpec), true)
              }
            >
              {sendingToStrategy ? "Checking…" : "Use in strategy"}
            </Button>
          )}
        </div>
        {/* Right-aligned at every width, so Load screen (last) stays put when the dates arrive (#548). */}
        <div className="flex flex-wrap items-center justify-end gap-2 self-end sm:self-auto">
          {datesDesc.length > 0 && (
            <DateNavigator
              currentDate={asOf}
              availableDates={datesDesc}
              compact
              onChangeDate={(d) => {
                setAsOf(d);
                onAsOfChange?.(d);
              }}
            />
          )}
          <Button type="button" variant="outline" size="sm" className="h-8 px-2.5 text-xs" onClick={() => setPickerOpen(true)}>
            Load screen
          </Button>
        </div>
      </div>

      {/* Keep the result controls in one short row; query authoring stays in a dialog. */}
      <div className="flex min-h-10 flex-wrap items-center justify-between gap-1.5 border-b border-line bg-surface-raised/30 px-2.5 py-1">
        {/* Left: Spec Order By & Limit Controls */}
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1">
            <span className="text-[10px] font-bold uppercase tracking-wider text-ink-muted">Sort by:</span>
            <Button
              type="button"
              onClick={handleOpenSortPicker}
              variant="outline"
              size="sm"
              className="h-auto max-w-[300px] gap-1 px-2 py-1 text-[10.5px] font-semibold text-accent"
              title={SCREEN_CONTROL_HINTS.sortBy}
            >
              {sortBy.length === 0 ? (
                <span className="text-ink-muted italic">Pick how to rank</span>
              ) : (
                <span className="truncate" title={sortBy[0].field ? `Exact name: ${sortBy[0].field}` : undefined}>
                  {/* A loaded screen's sort has no label: read the field's served title (#1004). */}
                  {sortBy[0].label ?? (sortBy[0].field ? servedLabel(screenFieldName(fields, sortBy[0].field)) : "expression")}
                </span>
              )}
              <span className="shrink-0 text-[9px]">⚙</span>
            </Button>
          </div>

          <Button
            type="button"
            onClick={handleSortDirToggle}
            disabled={sortBy.length === 0}
            variant="outline"
            size="sm"
            className="h-auto gap-1 px-2 py-1 text-[10.5px] font-semibold"
            title={SCREEN_CONTROL_HINTS.sortDirection(activeSortDir)}
          >
            <span>{activeSortDir === "desc" ? "Highest first" : "Lowest first"}</span>
            <span className="text-accent">{activeSortDir === "desc" ? "▼" : "▲"}</span>
          </Button>

          <div className="flex items-center gap-1 border-l border-line pl-2">
            <span className="text-[10px] font-bold uppercase tracking-wider text-ink-muted">Keep top:</span>
            <Select value={String(activeLimit)} onValueChange={(value) => handleLimitChange(Number(value))}>
              <SelectTrigger
                className="h-8 w-[76px] border-line bg-surface px-2 py-1 font-mono text-[10.5px]"
                title={SCREEN_CONTROL_HINTS.keepTop}
                aria-label={SCREEN_CONTROL_HINTS.keepTop}
              >
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {[10, 25, 50, 100, 200].map((limit) => (
                  <SelectItem key={limit} value={String(limit)} className="font-mono text-xs">
                    {limit}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>

        {/* Right: Results Count + View Mode Toggle */}
        <div className="flex items-center gap-2">
          <div className="flex items-center rounded border border-line bg-surface-sunk overflow-hidden text-[10px] font-bold">
            <Button
              type="button"
              onClick={() => {
                setViewMode("list");
                onViewModeChange?.("list");
              }}
              variant={viewMode === "list" ? "secondary" : "ghost"}
              size="icon"
              className="h-8 w-8 rounded-none"
              aria-label="List view"
              aria-pressed={viewMode === "list"}
              title="List view"
            >
              ☰
            </Button>
            <div className="w-px h-3 bg-line" />
            <Button
              type="button"
              onClick={() => {
                setViewMode("grid");
                onViewModeChange?.("grid");
              }}
              variant={viewMode === "grid" ? "secondary" : "ghost"}
              size="icon"
              className="h-8 w-8 rounded-none"
              aria-label="Chart grid view"
              aria-pressed={viewMode === "grid"}
              title="Chart grid view"
            >
              ⊞
            </Button>
          </div>
        </div>
      </div>

      <ScreenerFilterSummary
        // While a screen loads, the previous screen's filters are not its filters (#416).
        where={loading ? null : whereRoot}
        fields={fields}
        emptyLabel={loading ? `Loading ${loadingScreen}…` : canRun ? undefined : "No filter yet"}
        editorOpen={criteriaOpen}
        onToggleEditor={() => setCriteriaOpen((open) => !open)}
      />

      <Dialog open={criteriaOpen} onOpenChange={setCriteriaOpen}>
        <DialogContent
          size="lg"
          className="inset-x-0 bottom-0 top-auto max-h-[88dvh] w-full translate-x-0 translate-y-0 rounded-t-2xl p-0 sm:bottom-auto sm:left-[50%] sm:top-[50%] sm:w-[min(92vw,56rem)] sm:translate-x-[-50%] sm:translate-y-[-50%] sm:rounded-lg"
        >
          <DialogHeader className="border-b border-border px-4 py-3 pr-12">
            <DialogTitle className="text-base">Screen filters</DialogTitle>
            <DialogDescription>
              Refine the stock list. Results update as you change these rules.
            </DialogDescription>
          </DialogHeader>
          <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-5 pt-2">
          <UniverseTreeEditor
            node={whereRoot}
            isRoot
            fields={fields.length > 0 ? fields : [
              { name: "rs_rating", label: "RS Rating", category: "momentum" },
              { name: "technical_rating", label: "Technical Rating", category: "momentum" },
              { name: "close", label: "Price", category: "price" },
              { name: "market_cap", label: "Market Cap", category: "fundamental" },
              { name: "setup_quality_rating", label: "Setup Quality", category: "momentum" },
              { name: "atr_pct", label: "ATR %", category: "volatility" },
            ]}
            onChange={handleWhereChange}
          />
          </div>
        </DialogContent>
      </Dialog>

      {datesQuery.isError || datesQuery.isLoading ? (
        <div className="mx-3 mt-3">
          <PanelState
            size="inline"
            testId={datesQuery.isError ? "screen-dates-error" : "screen-dates-loading"}
            status={panelStatus(datesQuery, { what: "the dates with data, so the screen has no date to run on" })}
          />
        </div>
      ) : null}

      {/* Candidates Results */}
      {loading ? (
        <PanelState size="inline" className="mx-3 my-4" testId="screen-loading" status={{ kind: "loading", what: loadingScreen ?? "the screen" }} />
      ) : !canRun ? (
        <section className="mx-3 my-4 rounded-lg border border-dashed border-line p-4 text-sm" data-testid="screen-start">
          <h3 className="font-semibold text-ink">Start a screen</h3>
          <p className="mt-1 text-xs text-ink-muted">Results appear once the screen has a filter.</p>
          {presets.length > 0 ? (
            // One click to results: an example screen, rather than a query over the whole market (#610, #416).
            <div className="mt-3 flex flex-wrap items-center gap-2 text-xs" data-testid="screen-start-examples">
              <span className="font-medium text-ink">See results now with an example:</span>
              {presets.slice(0, 3).map((preset) => (
                <Button
                  key={preset.id}
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-7 px-2 text-xs"
                  onClick={() => onSelectPreset(preset.id)}
                >
                  {preset.label}
                </Button>
              ))}
            </div>
          ) : null}
          <p className="mt-3 text-xs text-ink-muted">Or build your own:</p>
          <ol className="mt-3 space-y-2 text-xs text-ink">
            <li className="flex flex-wrap items-center gap-2">
              <span>1.</span>
              <Button type="button" size="sm" className="h-7 px-2 text-xs" onClick={() => setCriteriaOpen(true)}>
                Add a filter
              </Button>
              <span className="text-ink-muted">which stocks qualify, e.g. price above its 50-day average</span>
            </li>
            <li className="flex flex-wrap items-center gap-2">
              <span>2.</span>
              <Button type="button" variant="outline" size="sm" className="h-7 px-2 text-xs" onClick={handleOpenSortPicker}>
                Pick how to rank
              </Button>
              <span className="text-ink-muted">the field or formula that orders them</span>
            </li>
            <li className="flex flex-wrap items-center gap-2">
              <span>3.</span>
              <span className="font-medium">Choose how many to keep</span>
              <span className="text-ink-muted">with Keep top, above</span>
            </li>
          </ol>
          <p className="mt-3 text-xs text-ink-muted">
            Or{" "}
            <Button type="button" variant="link" className="h-auto p-0 text-xs" onClick={() => setPickerOpen(true)}>
              load a saved screen
            </Button>
            .
          </p>
        </section>
      ) : (
      <div className="min-w-0">
        <ScreenerMembershipHistory>
          <MembershipOverTime
            spec={querySpec}
            asOf={asOf}
            height={120}
            showSectorComposition
            priceTicker={chartTicker}
            onOpenTicker={setReviewTicker}
            markDate={asOf}
            onPickDate={(date) => {
              setAsOf(date);
              onAsOfChange?.(date);
            }}
          />
        </ScreenerMembershipHistory>
        {/* A failed run shows no rows: not an empty "no matches" table, nor an earlier run's rows (#418). */}
        {viewMode === "list" ? (
          <>
            <div className="min-w-0 overflow-x-auto">
              <DataTable<RankedRow>
                rows={rows}
                columns={[...panelColumns, ...extraColumns]}
                viewId={`inline-screener.v2.${activePresetId || "custom"}`}
                getRowId={(r) => `${r.ticker}-${r.rank}`}
                status={resultsStatus}
                sortMode="server"
                sortBy={sortBy}
                onRowClick={(row) => setSelectedTicker(String(row.ticker ?? "").toUpperCase())}
                rowHighlight={(row) => String(row.ticker ?? "").toUpperCase() === chartTicker}
                fieldCatalog={fields}
                onAddColumn={handleOpenAddColumn}
                onRemoveColumn={handleRemoveColumn}
                onSortByChange={handleSortByChange}
                density="compact"
                showDensityToggle={false}
                height="natural"
              />
            </div>
          </>
        ) : resultsStatus.kind !== "ready" ? (
          <PanelState size="row" testId="screen-results-state" status={resultsStatus} />
        ) : (
          rows.length > 0 && (
            <div
              className="grid gap-2 p-2"
              style={{ gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 180px), 1fr))" }}
            >
              {rows.map((r, idx) => (
                <MiniSparklineCard
                  key={`${r.ticker}-${idx}`}
                  row={r}
                  rank={idx + 1}
                  sparkline={sparklinesQuery.data?.series[String(r.ticker ?? "").toUpperCase()] ?? []}
                  sparklineLoading={sparklinesQuery.isLoading}
                  sparklineError={sparklinesQuery.error instanceof Error ? sparklinesQuery.error.message : null}
                  onClick={() => setSelectedTicker(String(r.ticker ?? "").toUpperCase())}
                  tickerLink={{
                    asOf,
                    from: chartOrigin,
                    title: `${r.ticker} summary for ${asOf}; open in a new tab for the full chart`,
                    // The card is selected for the membership chart, as a click on it does, and its summary opens.
                    onOpen: (ticker) => {
                      setSelectedTicker(ticker.trim().toUpperCase());
                      setQuickTicker(ticker);
                    },
                  }}
                />
              ))}
            </div>
          )
        )}
        {quickTicker && asOf ? (
          <V3TickerQuickLook
            ticker={quickTicker}
            asOf={asOf}
            tickers={quickLook.tickers}
            row={quickLook.rowFor(quickTicker)}
            fields={quickLook.fields}
            chartOrigin={chartOrigin}
            onStep={setQuickTicker}
            onClose={() => setQuickTicker(null)}
          />
        ) : null}
        {reviewTicker ? (
          <MembershipTickerInspect
            ticker={reviewTicker}
            asOfDate={asOf}
            onClose={() => setReviewTicker(null)}
            onOpenFullChart={() => openTicker(reviewTicker)}
          />
        ) : null}
      </div>
      )}

      {/* Unified Screen Picker Dialog */}
      <ScreenPickerDialog
        isOpen={pickerOpen}
        onClose={() => setPickerOpen(false)}
        templates={presets}
        templatesLoading={templatesLoading}
        templatesError={templatesError}
        screens={savedScreens}
        screensLoading={savedScreensLoading}
        screensError={savedScreensError}
        screensWarning={savedScreensWarning}
        onRetryLoad={onRetrySavedScreens}
        onRetryTemplates={onRetryTemplates}
        onSelectTemplate={onSelectPreset}
        onSelectScreen={(s) => {
          onSelectSaved(s);
          setPickerOpen(false);
        }}
      />
    </div>
  );
}
