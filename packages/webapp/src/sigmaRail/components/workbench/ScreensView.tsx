import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Button } from "@sb/webapp-core/components/ui/button";
import type { ChartOrigin } from "../../routes";
import { savedScreenNotice } from "../../lib/screenStart";
import { createSavedScreen, updateSavedScreen } from "../../api/screens";
import { SAVED_SCREENS_QUERY, SCREEN_TEMPLATES_QUERY, screenTemplateDetailQuery } from "../../lib/screenCatalogQueries";
import { PanelState } from "../PanelState";
import { joinWords } from "../../lib/joinWords";
import { isScreenQuery, newScreenQuery } from "../strategyV3/screenDocument";
import type { V3Query } from "../strategyV3/v3Document";
import { InlineScreenerPanel } from "./InlineScreenerPanel";
import { SaveScreenDialog } from "./SaveScreenDialog";
import type { SavedScreen, ScreenTemplateSummary } from "../../types";

interface ScreensViewProps {
  /** The built-in screen to show; "" for none (a new screen). */
  initialTemplateId?: string;
  /** The page's date; null or empty for the latest session. */
  initialAsOfDate?: string | null;
  /** Use in strategy: the screen's query, unchanged, and the name the draft takes (ADR 0113 rule 3). */
  onSendToStrategy?: (query: V3Query, name: string) => void;
  initialViewMode?: "list" | "grid" | null;
  onViewModeChange?: (mode: "list" | "grid") => void;
  onTemplateChange?: (templateId: string) => void;
  onSavedScreenChange?: (screen: SavedScreen | null) => void;
  /** An edited query, so the address carries it (`?q=`); null when the screen is as loaded. */
  onQueryChange?: (query: V3Query | null) => void;
  onAsOfChange?: (date: string | null) => void;
  /** The edited query the address carries: it is the screen until the person changes it. */
  initialQuery?: V3Query | null;
  /** The saved screen Studio has loaded (kept across tab switches and in the address). */
  loadedScreen?: SavedScreen | null;
  /** The address names a saved screen not yet known: nothing runs meanwhile (#416). */
  savedScreenPending?: boolean;
  /** The person's id, for the unlisted-screens notice. */
  userId?: string | null;
  /** The condition charts' period the person chose, kept in the address (#1143). */
  chartsPeriod?: { start: string; end: string } | null;
  onChartsPeriodChange?: (period: { start: string; end: string }) => void;
  /** Kept for the address's chart links; a ticker opens its quick look first (#516). */
  onNavigateToChart?: (ticker: string, asOfDate: string, from?: ChartOrigin | null) => void;
}

const sameQuery = (a: V3Query | null | undefined, b: V3Query | null | undefined) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/**
 * The Screener page (#1142): which screen is shown, its query as the person edits it, Save and
 * Use in strategy. Every screen is a version 3 query (ADR 0113 rule 1).
 */
export function ScreensView({
  initialTemplateId = "minervini_trend_template",
  initialAsOfDate = null,
  onSendToStrategy,
  initialViewMode,
  onViewModeChange,
  onTemplateChange,
  onSavedScreenChange,
  onQueryChange,
  onAsOfChange,
  initialQuery = null,
  loadedScreen = null,
  savedScreenPending = false,
  userId = null,
  chartsPeriod = null,
  onChartsPeriodChange,
}: ScreensViewProps) {
  const [templateId, setTemplateId] = useState(initialTemplateId);
  useEffect(() => {
    if (initialTemplateId !== templateId && initialTemplateId) setTemplateId(initialTemplateId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialTemplateId]);
  const [asOf, setAsOf] = useState<string | null>(initialAsOfDate || null);
  useEffect(() => {
    if ((initialAsOfDate || null) !== asOf) setAsOf(initialAsOfDate || null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialAsOfDate]);

  const templatesQuery = useQuery({ ...SCREEN_TEMPLATES_QUERY });
  const templates: ScreenTemplateSummary[] = useMemo(() => templatesQuery.data ?? [], [templatesQuery.data]);
  const savedScreensQuery = useQuery({ ...SAVED_SCREENS_QUERY });
  const savedScreens = savedScreensQuery.data?.screens ?? [];

  const [activeSaved, setActiveSaved] = useState<SavedScreen | null>(loadedScreen);
  useEffect(() => {
    if (loadedScreen && String(loadedScreen.id) !== String(activeSaved?.id ?? "")) setActiveSaved(loadedScreen);
    if (!loadedScreen && activeSaved && !savedScreenPending) setActiveSaved(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadedScreen?.id]);
  const savedLoading = savedScreenPending && !activeSaved;

  const templateDetail = useQuery({
    ...screenTemplateDetailQuery(templateId),
    enabled: Boolean(templateId) && !activeSaved && !savedLoading,
  });
  const templateQuery = isScreenQuery(templateDetail.data?.spec) ? (templateDetail.data!.spec as unknown as V3Query) : null;
  const savedQuery = activeSaved && isScreenQuery(activeSaved.spec) ? (activeSaved.spec as unknown as V3Query) : null;
  /** The query as loaded: the saved screen's, the template's, or a new screen's. */
  const blank = useMemo(() => newScreenQuery(), []);
  const base: V3Query | null = activeSaved ? savedQuery : templateId ? templateQuery : blank;
  const baseKey = activeSaved ? `s:${activeSaved.id}` : templateId ? `t:${templateId}` : "new";

  // The query the person edits. The address's query is the screen until another is chosen.
  const [edited, setEdited] = useState<{ on: string; query: V3Query } | null>(() =>
    initialQuery ? { on: "address", query: initialQuery } : null,
  );
  const query = edited && (edited.on === baseKey || edited.on === "address") ? edited.query : base;
  const isEdited = Boolean(edited && base && !sameQuery(query, base));

  const changeQuery = useCallback(
    (next: V3Query) => {
      setEdited({ on: baseKey, query: next });
      onQueryChange?.(next);
    },
    [baseKey, onQueryChange],
  );
  const forget = () => {
    setEdited(null);
    onQueryChange?.(null);
  };

  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const selectTemplate = (id: string) => {
    setSavedNotice(null);
    forget();
    setActiveSaved(null);
    setTemplateId(id);
    onSavedScreenChange?.(null);
    onTemplateChange?.(id);
  };
  const selectSaved = (screen: SavedScreen) => {
    if (screen.is_system) return selectTemplate(String(screen.id));
    setSavedNotice(null);
    forget();
    setActiveSaved(screen);
    onSavedScreenChange?.(screen);
  };

  // Save: a saved screen of one's own is updated; anything else saves as a new screen.
  const [saveOpen, setSaveOpen] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const ownSaved = activeSaved && !activeSaved.is_shared ? activeSaved : null;
  const templateLabel = templates.find((t) => t.id === templateId)?.label ?? templateDetail.data?.label;
  const screenName = activeSaved ? activeSaved.name : templateId ? (templateLabel ?? templateId) : null;
  const screenKind = activeSaved ? (activeSaved.is_shared ? "Shared screen" : "Saved screen") : templateId ? "System template" : null;
  const persist = useMutation({
    mutationFn: async (payload: { name: string; description?: string }) => {
      if (!query) throw new Error("Nothing to save");
      const name = payload.name.trim();
      if (!name) throw new Error("Screen name is required.");
      const body = { name, description: payload.description, spec: query };
      return ownSaved ? updateSavedScreen(ownSaved.id, body) : createSavedScreen(body);
    },
    onSuccess: (screen) => {
      setActiveSaved(screen);
      setEdited(null);
      onQueryChange?.(null);
      onSavedScreenChange?.(screen);
      setSaveOpen(false);
      setSavedNotice(savedScreenNotice(screen.name));
      void savedScreensQuery.refetch();
    },
    onError: (err: Error) => setSaveError(err?.message || "Failed to save screen."),
  });

  const pageRequests = [
    { key: "templates", what: "the built-in screens", waiting: "the built-in screens", query: templatesQuery },
    { key: "saved", what: "your saved screens", waiting: "your saved screens", query: savedScreensQuery },
    { key: "template", what: "the chosen screen", waiting: "the chosen screen", query: templateDetail },
  ];
  const failed = pageRequests.filter((r) => r.query.isError);
  const pending = pageRequests.filter((r) => r.query.isLoading && r.query.fetchStatus !== "idle");
  const loadingScreen = savedLoading ? "the saved screen" : !query && templateId && !templateDetail.isError ? (templateLabel ?? "the screen") : null;
  const originRef = useRef<ChartOrigin | null>(null);
  originRef.current = activeSaved && !isEdited ? { kind: "screen", id: String(activeSaved.id) } : null;

  return (
    <div className="h-full min-h-0 w-full overflow-y-auto overscroll-y-contain bg-canvas">
      {failed.length > 0 ? (
        <div className="space-y-1 border-b border-line px-3 py-2" data-testid="screens-request-errors">
          {failed.map((r) => (
            <PanelState
              key={r.key}
              size="inline"
              testId={`screens-error-${r.key}`}
              status={{ kind: "failed", what: r.what, error: r.query.error, retrying: r.query.isFetching, onRetry: () => void r.query.refetch() }}
            />
          ))}
        </div>
      ) : null}
      {pending.length > 0 ? (
        <div className="border-b border-line px-3 py-1.5">
          <PanelState
            size="inline"
            testId="screens-waiting"
            status={{ kind: "loading", what: joinWords(pending.map((r) => r.waiting)), onRetry: () => pending.forEach((r) => void r.query.refetch()) }}
          />
        </div>
      ) : null}
      {savedNotice ? (
        <div role="status" className="flex items-center justify-between gap-2 border-b border-line bg-accent-soft/40 px-3 py-1.5 text-xs text-ink">
          <span>{savedNotice}</span>
          <Button type="button" variant="ghost" size="sm" className="h-6 px-2 text-xs" onClick={() => setSavedNotice(null)}>
            Dismiss
          </Button>
        </div>
      ) : null}
      <InlineScreenerPanel
        query={loadingScreen ? null : query}
        loaded={Boolean(activeSaved || templateId)}
        onQueryChange={changeQuery}
        asOf={asOf}
        onAsOfChange={(date) => {
          setAsOf(date);
          onAsOfChange?.(date);
        }}
        presets={templates}
        savedScreens={savedScreens}
        unlisted={savedScreensQuery.data?.unlisted ?? []}
        userId={userId}
        savedScreensLoading={savedScreensQuery.isLoading}
        savedScreensError={savedScreensQuery.error instanceof Error ? savedScreensQuery.error.message : null}
        onRetrySavedScreens={() => void savedScreensQuery.refetch()}
        onRetryTemplates={() => void templatesQuery.refetch()}
        templatesLoading={templatesQuery.isLoading}
        templatesError={templatesQuery.error instanceof Error ? templatesQuery.error.message : null}
        onSelectPreset={selectTemplate}
        onSelectSaved={selectSaved}
        onSave={() => {
          setSaveError(null);
          setSaveOpen(true);
        }}
        onSendToStrategy={
          onSendToStrategy
            ? (q) => onSendToStrategy(q, screenName ? (isEdited ? `${screenName} (edited)` : screenName) : "My screen")
            : undefined
        }
        chartOrigin={originRef.current}
        initialViewMode={initialViewMode}
        onViewModeChange={onViewModeChange}
        screenName={screenName}
        screenKind={screenKind}
        editedFrom={isEdited ? (activeSaved ? "saved screen" : templateId ? "template" : null) : null}
        loadingScreen={loadingScreen}
        chartsPeriod={chartsPeriod}
        onChartsPeriodChange={onChartsPeriodChange}
      />
      <SaveScreenDialog
        open={saveOpen}
        defaultName={ownSaved?.name ?? (templateLabel ? `${templateLabel} (edited)` : "My screen")}
        isUpdate={Boolean(ownSaved)}
        isShared={Boolean(activeSaved?.is_shared)}
        error={saveError}
        onCancel={() => setSaveOpen(false)}
        onConfirm={(payload) => persist.mutate(payload)}
      />
    </div>
  );
}
