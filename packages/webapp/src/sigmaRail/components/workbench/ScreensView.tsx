import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import type { ChartOrigin } from "../../routes";
import { savedScreenNotice } from "../../lib/screenStart";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { createSavedScreen, updateSavedScreen } from "../../api/screens";
import { fetchScreenToV3Query } from "../../api/screenToV3";
import type { V3Query } from "../strategyV3/v3Document";
import {
  SAVED_SCREENS_QUERY,
  SCREEN_FIELDS_QUERY,
  SCREEN_TEMPLATES_QUERY,
  screenTemplateDetailQuery,
} from "../../lib/screenCatalogQueries";
import { PanelState } from "../PanelState";
import { joinWords } from "../../lib/joinWords";
import { InlineScreenerPanel, type OriginScreen } from "./InlineScreenerPanel";
import { SaveScreenDialog } from "./SaveScreenDialog";
import type {
  IrWhereNode,
  SavedScreen,
  ScreenTemplateDetail,
  ScreenTemplateSummary,
  UniverseQueryV1,
} from "../../types";

const todayIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

interface ScreensViewProps {
  initialTemplateId?: string;
  initialAsOfDate?: string;
  onNavigateToChart: (ticker: string, asOfDate: string, from?: ChartOrigin | null) => void;
  /** Called only for a screen the Spec converted: `query` is its version 3 Universe query (#624). */
  onSendToStrategy?: (spec: UniverseQueryV1, name: string, query: V3Query) => void;
  /** Results layout from the URL (`?view=`). */
  initialViewMode?: "list" | "grid" | null;
  /** Report layout changes so the address can carry them. */
  onViewModeChange?: (mode: "list" | "grid") => void;
  /** Report the selected template so the address can carry it (?template=). */
  onTemplateChange?: (templateId: string) => void;
  /** Report the selected saved screen (App reloads its spec + baseline) or null. */
  onSavedScreenChange?: (screen: SavedScreen | null) => void;
  /** Report the live spec so an altered screen can be shared as filter chips. */
  onSpecChange?: (spec: UniverseQueryV1) => void;
  /** Report the as-of date so the address can carry it (?as_of=). */
  onAsOfChange?: (date: string) => void;
  /** Applied filter chips from the address, if the screen was altered. */
  initialWhere?: IrWhereNode | null;
  /**
   * The saved screen Studio has loaded (App keeps it across tab switches and the address). The
   * panel shows it, ticker links name it while it is unedited (#473, #514), and Use in strategy
   * sends it (#515).
   */
  loadedScreen?: SavedScreen | null;
  /**
   * The address names a saved screen Studio is still looking up (`?screen=`). Until it arrives
   * the page runs nothing and says it is loading, rather than running the default template (#416).
   */
  savedScreenPending?: boolean;
}

/** A served reason as its own sentence: a capital first letter and one full stop. */
function asSentence(reason: string): string {
  const text = reason.trim().replace(/\.$/, "");
  return text ? `${text.charAt(0).toUpperCase()}${text.slice(1)}.` : "";
}

/** Where the panel's spec came from: a template (`t:<id>`) or a saved screen (`s:<id>`). */
const templateSource = (id: string) => `t:${id}`;
const savedSource = (id: string | number) => `s:${id}`;

export function ScreensView({
  initialTemplateId = "minervini_trend_template",
  initialAsOfDate = todayIso(),
  onNavigateToChart,
  onSendToStrategy,
  initialViewMode,
  onViewModeChange,
  onTemplateChange,
  onSavedScreenChange,
  onSpecChange,
  onAsOfChange,
  initialWhere,
  loadedScreen = null,
  savedScreenPending = false,
}: ScreensViewProps) {
  const queryClient = useQueryClient();
  const [selectedTemplateId, setSelectedTemplateId] = useState(initialTemplateId);
  const [asOfDate, setAsOfDate] = useState(initialAsOfDate);

  useEffect(() => {
    if (initialTemplateId && initialTemplateId !== selectedTemplateId) {
      setSelectedTemplateId(initialTemplateId);
    }
  }, [initialTemplateId]);

  useEffect(() => {
    if (initialAsOfDate && initialAsOfDate !== asOfDate) {
      setAsOfDate(initialAsOfDate);
    }
  }, [initialAsOfDate]);


  const templatesQuery = useQuery({
    ...SCREEN_TEMPLATES_QUERY,
  });
  const templates: ScreenTemplateSummary[] = useMemo(
    () => templatesQuery.data || [],
    [templatesQuery.data],
  );

  // Which custom saved screen (if any) is loaded → Save overwrites it instead of creating new.
  const [activeSaved, setActiveSaved] = useState<SavedScreen | null>(loadedScreen);
  // A saved screen named by the address and not yet known: nothing else loads meanwhile (#416).
  const savedLoading = savedScreenPending && !loadedScreen && !activeSaved;

  // The template's definition is only needed when no saved screen is shown.
  const templateDetailQuery = useQuery({
    ...screenTemplateDetailQuery(selectedTemplateId),
    enabled: !!selectedTemplateId && !loadedScreen && !savedLoading,
  });

  const fieldsQuery = useQuery({
    ...SCREEN_FIELDS_QUERY,
  });

  const savedScreensQuery = useQuery({
    ...SAVED_SCREENS_QUERY,
  });
  const savedScreens = savedScreensQuery.data?.screens ?? [];

  const baseSpec = templateDetailQuery.data?.spec || null;

  // inlineSpec is the live spec the panel is editing (from template or loaded screen).
  const [inlineSpec, setInlineSpec] = useState<UniverseQueryV1 | null>(loadedScreen?.spec ?? baseSpec);
  // The screen inlineSpec was loaded from. While it is not the screen chosen, the chosen screen's
  // definition is still on its way and the panel runs nothing (#416).
  const [inlineFrom, setInlineFrom] = useState<string | null>(
    loadedScreen ? savedSource(loadedScreen.id) : baseSpec ? templateSource(selectedTemplateId) : null,
  );

  // This view remounts on every tab switch; the screen Studio has loaded comes back with it
  // rather than the default template (#515). A screen loaded from the address arrives the same way.
  const loadedId = loadedScreen ? String(loadedScreen.id) : null;
  const previousLoadedId = useRef(loadedId);
  useEffect(() => {
    const hadLoaded = previousLoadedId.current;
    previousLoadedId.current = loadedId;
    // Studio let the loaded screen go: the selected template is the screen again, once it is known.
    if (!loadedScreen) {
      if (hadLoaded) setActiveSaved(null);
      return;
    }
    if (String(activeSaved?.id ?? "") === loadedId) return;
    setActiveSaved(loadedScreen);
    setInlineSpec(loadedScreen.spec);
    setInlineFrom(savedSource(loadedScreen.id));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadedId]);

  useEffect(() => {
    // The template's spec arrives after the query loads; it must not replace a loaded screen.
    // When the loaded screen is let go (a template picked, even the one already selected), the
    // template comes back.
    if (baseSpec && !loadedId) {
      setInlineSpec(baseSpec);
      setInlineFrom(templateSource(selectedTemplateId));
      setActiveSaved(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [baseSpec, loadedId]);

  // A stable handler, so the results table's columns aren't rebuilt on every render.
  const navigateToChart = useRef(onNavigateToChart);
  useEffect(() => {
    navigateToChart.current = onNavigateToChart;
  }, [onNavigateToChart]);
  const openTicker = useCallback(
    (ticker: string, from: ChartOrigin | null) => navigateToChart.current(ticker, asOfDate, from),
    [asOfDate],
  );

  const originScreen: OriginScreen | null = useMemo(
    () => (activeSaved?.spec ? { id: String(activeSaved.id), spec: activeSaved.spec } : null),
    [activeSaved],
  );

  // Use in strategy asks the Spec first (ADR 0071 rule 7, #624). A screen that can't be a Universe
  // query is refused here, with the served reason, and Screens stays as it is; only a usable one
  // goes to Strategies. A newer screen or a newer click drops an older answer.
  const [strategyCheck, setStrategyCheck] = useState<{ pending: true } | { refusal: string } | null>(null);
  const strategyCheckSeq = useRef(0);
  const dropStrategyCheck = useCallback(() => {
    strategyCheckSeq.current += 1;
    setStrategyCheck(null);
  }, []);
  const sendToStrategy = useCallback(
    (sp: UniverseQueryV1, name: string) => {
      if (!onSendToStrategy) return;
      const seq = (strategyCheckSeq.current += 1);
      setStrategyCheck({ pending: true });
      fetchScreenToV3Query(sp)
        .then((answer) => {
          if (strategyCheckSeq.current !== seq) return;
          if (answer.usable) {
            setStrategyCheck(null);
            onSendToStrategy(sp, name, answer.query);
          } else {
            setStrategyCheck({ refusal: `The screen “${name}” can't be used in a strategy yet. ${asSentence(answer.reason)}` });
          }
        })
        .catch((err: unknown) => {
          if (strategyCheckSeq.current !== seq) return;
          const why = err instanceof Error && err.message ? err.message : "the request failed";
          setStrategyCheck({ refusal: `Could not check whether the screen “${name}” can be used in a strategy. ${asSentence(why)}` });
        });
    },
    [onSendToStrategy],
  );

  const handleInlineSpecChange = useCallback(
    (newSpec: UniverseQueryV1) => {
      dropStrategyCheck();
      setInlineSpec(newSpec);
      onSpecChange?.(newSpec);
    },
    [onSpecChange, dropStrategyCheck],
  );

  // Said once a save succeeds: the name it was saved under and where to find it again (#554).
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  const handleSelectTemplate = useCallback(
    (id: string) => {
      setSavedNotice(null);
      dropStrategyCheck();
      setActiveSaved(null);
      setSelectedTemplateId(id);
      // A template already fetched shows at once; otherwise the panel waits for it.
      const cached = queryClient.getQueryData<ScreenTemplateDetail>(screenTemplateDetailQuery(id).queryKey);
      if (cached?.spec) {
        setInlineSpec(cached.spec);
        setInlineFrom(templateSource(id));
      }
      onSavedScreenChange?.(null);
      onTemplateChange?.(id);
    },
    [onSavedScreenChange, onTemplateChange, queryClient, dropStrategyCheck],
  );

  // ---- Load a saved screen (system template or custom) ----
  // A load is not an edit: Studio is told which screen was chosen, not handed its spec as a
  // change, so the address carries the screen's reference rather than its tree (#417).
  const handleSelectSaved = useCallback(
    (screen: SavedScreen) => {
      setSavedNotice(null);
      dropStrategyCheck();
      if (screen.is_system) {
        // A system screen id matches a template id → load via template detail.
        setActiveSaved(null);
        setSelectedTemplateId(String(screen.id));
        onSavedScreenChange?.(null);
        onTemplateChange?.(String(screen.id));
        if (screen.spec) {
          setInlineSpec(screen.spec);
          setInlineFrom(templateSource(String(screen.id)));
        }
      } else {
        setActiveSaved(screen);
        // Keep the dropdown on its current template but swap the live spec.
        setSelectedTemplateId((cur) => cur || initialTemplateId);
        onSavedScreenChange?.(screen);
        setInlineSpec(screen.spec);
        setInlineFrom(savedSource(screen.id));
      }
    },
    [initialTemplateId, onSavedScreenChange, onTemplateChange, dropStrategyCheck],
  );

  // ---- Save dialog state ----
  const [saveOpen, setSaveOpen] = useState(false);
  const [saveName, setSaveName] = useState("");
  const [saveSpec, setSaveSpec] = useState<UniverseQueryV1 | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  const defaultSaveName = useMemo(() => {
    if (activeSaved) return activeSaved.name;
    const t = templates.find((x) => x.id === selectedTemplateId);
    return t ? `${t.label} (edited)` : "My Custom Screen";
  }, [activeSaved, templates, selectedTemplateId]);

  const openSave = useCallback(
    (spec: UniverseQueryV1) => {
      setSaveSpec(spec);
      setSaveName(activeSaved?.name ?? defaultSaveName);
      setSaveError(null);
      setSaveOpen(true);
    },
    [activeSaved, defaultSaveName],
  );

  const persistMutation = useMutation({
    mutationFn: async (payload: { name: string; description?: string }) => {
      if (!saveSpec) throw new Error("Nothing to save");
      const cleanName = payload.name.trim();
      if (!cleanName) throw new Error("Screen name is required.");
      const body = { name: cleanName, description: payload.description, spec: saveSpec };
      if (activeSaved) {
        return updateSavedScreen(activeSaved.id, body);
      }
      return createSavedScreen(body);
    },
    onSuccess: (screen) => {
      setActiveSaved(screen);
      setInlineFrom(savedSource(screen.id));
      // Studio keeps the saved screen loaded across tab switches and in the address.
      onSavedScreenChange?.(screen);
      setSaveOpen(false);
      setSavedNotice(savedScreenNotice(screen.name));
      savedScreensQuery.refetch();
    },
    onError: (err: Error) => {
      setSaveError(err?.message || "Failed to save screen.");
    },
  });

  const confirmSave = (payload: { name: string; description?: string }) => {
    setSaveName(payload.name.trim());
    persistMutation.mutate(payload);
  };

  // Every request the page needs: a failure says what failed with a Retry, and a pending one says
  // at once what the page is loading (#418, #1000).
  const pageRequests = [
    { key: "templates", what: "the built-in screens", waiting: "the built-in screens", query: templatesQuery },
    { key: "fields", what: "the fields for filters and columns", waiting: "the fields", query: fieldsQuery },
    { key: "saved", what: "your saved screens", waiting: "your saved screens", query: savedScreensQuery },
    { key: "template", what: "the chosen screen", waiting: "the chosen screen", query: templateDetailQuery },
  ];
  // The screen shown, by name and kind (#417), and the one still loading, if any (#416).
  const templateLabel = (id: string) =>
    templates.find((t) => t.id === id)?.label ??
    (id === selectedTemplateId ? templateDetailQuery.data?.label : undefined) ??
    savedScreens.find((s) => s.is_system && String(s.id) === id)?.name ??
    id;
  const shownSaved = activeSaved ?? loadedScreen;
  // The chosen template's definition has not arrived (still loading, or failed).
  const templateMissing = !shownSaved && Boolean(selectedTemplateId) && inlineFrom !== templateSource(selectedTemplateId);
  const loadingScreen = savedLoading
    ? "the saved screen"
    : loadedScreen && inlineFrom !== savedSource(loadedScreen.id)
      ? loadedScreen.name
      : templateMissing && !templateDetailQuery.isError
        ? templateLabel(selectedTemplateId)
        : null;
  // A template that failed to load shows no spec, never the previous screen's under its name: the
  // page says what failed with a Retry, and only a tree the address carries can run (#416).
  const panelSpec = templateMissing && templateDetailQuery.isError ? null : inlineSpec;
  const screenName = shownSaved ? shownSaved.name : selectedTemplateId ? templateLabel(selectedTemplateId) : null;
  const screenKind = shownSaved ? (shownSaved.is_shared ? "Shared screen" : "Saved screen") : screenName ? "System template" : null;

  const failedRequests = pageRequests.filter((r) => r.query.isError);
  const pendingRequests = pageRequests.filter((r) => r.query.isLoading);

  return (
    <div className="h-full min-h-0 w-full overflow-y-auto overscroll-y-contain bg-canvas">
        {failedRequests.length > 0 ? (
          <div className="space-y-1 border-b border-line px-3 py-2" data-testid="screens-request-errors">
            {failedRequests.map((r) => (
              <PanelState
                key={r.key}
                size="inline"
                testId={`screens-error-${r.key}`}
                status={{
                  kind: "failed",
                  what: r.what,
                  error: r.query.error,
                  retrying: r.query.isFetching,
                  onRetry: () => void r.query.refetch(),
                }}
              />
            ))}
          </div>
        ) : null}
        {pendingRequests.length > 0 ? (
          <div className="border-b border-line px-3 py-1.5">
            <PanelState
              size="inline"
              testId="screens-waiting"
              status={{
                kind: "loading",
                what: joinWords(pendingRequests.map((r) => r.waiting)),
                onRetry: () => pendingRequests.forEach((r) => void r.query.refetch()),
              }}
            />
          </div>
        ) : null}
        {savedNotice ? (
          <div
            role="status"
            className="flex items-center justify-between gap-2 border-b border-line bg-accent-soft/40 px-3 py-1.5 text-xs text-ink"
          >
            <span>{savedNotice}</span>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-6 px-2 text-xs"
              onClick={() => setSavedNotice(null)}
            >
              Dismiss
            </Button>
          </div>
        ) : null}
        {strategyCheck && "refusal" in strategyCheck ? (
          <div
            role="alert"
            data-testid="use-in-strategy-refusal"
            className="flex items-start justify-between gap-2 border-b border-warn/40 bg-warn-soft px-3 py-1.5 text-xs text-warn"
          >
            <span className="min-w-0 [overflow-wrap:anywhere]">{strategyCheck.refusal}</span>
            <Button type="button" variant="ghost" size="sm" className="h-6 shrink-0 px-2 text-xs" onClick={dropStrategyCheck}>
              Dismiss
            </Button>
          </div>
        ) : null}
        <InlineScreenerPanel
          sendingToStrategy={Boolean(strategyCheck && "pending" in strategyCheck)}
          spec={panelSpec}
          activePresetId={null}
          asOf={asOfDate}
          onAsOfChange={(d) => {
            setAsOfDate(d);
            onAsOfChange?.(d);
          }}
          presets={templates}
          savedScreens={savedScreens}
          savedScreensLoading={savedScreensQuery.isLoading}
          savedScreensError={
            savedScreensQuery.error instanceof Error ? savedScreensQuery.error.message : null
          }
          savedScreensWarning={
            templates.length === 0 && savedScreens.length === 0
              ? savedScreensQuery.data?.shared_catalog_warning ?? null
              : null
          }
          onRetrySavedScreens={() => void savedScreensQuery.refetch()}
          onRetryTemplates={() => void templatesQuery.refetch()}
          templatesLoading={templatesQuery.isLoading}
          templatesError={
            templatesQuery.error instanceof Error ? templatesQuery.error.message : null
          }
          fields={fieldsQuery.data ?? []}
          onSpecChange={handleInlineSpecChange}
          onSelectPreset={handleSelectTemplate}
          onSelectSaved={handleSelectSaved}
          onSaveTemplate={openSave}
          onSendToStrategy={
            onSendToStrategy
              ? (sp, edited) => {
                  // Named after the loaded screen or template, as edited only when it was (#534).
                  const source = activeSaved?.name ?? templates.find((x) => x.id === selectedTemplateId)?.label;
                  sendToStrategy(sp, source ? (edited ? `${source} (edited)` : source) : defaultSaveName);
                }
              : undefined
          }
          onOpenTicker={openTicker}
          originScreen={originScreen}
          templateSpec={activeSaved ? null : baseSpec}
          initialViewMode={initialViewMode}
          onViewModeChange={onViewModeChange}
          initialWhere={initialWhere}
          screenName={screenName}
          screenKind={screenKind}
          loadingScreen={loadingScreen}
        />
      <SaveScreenDialog
        open={saveOpen}
        defaultName={saveName}
        isUpdate={!!activeSaved}
        isShared={!!activeSaved?.is_shared}
        error={saveError}
        onCancel={() => setSaveOpen(false)}
        onConfirm={confirmSave}
      />
    </div>
  );
}
