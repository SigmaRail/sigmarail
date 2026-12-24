import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useGenerateLocalePath } from "@sb/webapp-core/hooks";
import { fetchBacktestSpecDetail, fetchBacktestSpecs } from "../../api/backtests";
import { fetchCatalogTemplates } from "../../api/strategy";
import type { BacktestSpecSummary } from "../../types";
import { CopyIdBadge } from "../CopyIdBadge";
import { IdBadge } from "../IdBadge";
import { PanelState } from "../PanelState";
import { NameCopyDialog } from "../strategyV3/NameCopyDialog";
import { focusPage, useFocusReturn } from "../strategyV3/focusReturn";
import { startCopy } from "../strategyV3/strategyCopy";
import { describeSaved, describeTrades, kindLabel } from "./libraryCard";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Input } from "@sb/webapp-core/components/ui/input";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@sb/webapp-core/components/ui/dropdown-menu";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@sb/webapp-core/components/ui/dialog";

/** Studio compose only lists AST templates that compile against the current pipeline. */
const STUDIO_STRATEGY_TEMPLATE_IDS = [
  "minervini_sepa",
  "minervini_sepa_eps_beat",
  "minervini_sepa_eps_beat_override",
  "minervini_sepa_weighted",
] as const;

/** The library opens on version 3 only: it is the one authoring schema (ADR 0025, issue #419). */
const DEFAULT_SCHEMA_FILTERS: Array<"v3" | "legacy"> = ["v3"];

/** Why a row can't be opened or copied, or null when it can. */
export function legacyBlockReason(spec: BacktestSpecSummary): string | null {
  if (spec.schema_status === "v3") return null;
  return spec.catalog_template_id
    ? "Schema 2 template: read-only. Write a new version 3 strategy instead."
    : "Saved before version 3: read-only history. It can't be opened or copied.";
}

interface SpecLibraryModalProps {
  isOpen: boolean;
  onClose: () => void;
  /** Open: load into compose (navigate to ir_id). */
  onSelectSpec: (spec: BacktestSpecSummary) => void;
  /** Open the copy just saved, by its new ir_id. Without it the library offers no Copy. */
  onCopied?: (irId: string) => void;
}

export function SpecLibraryModal({
  isOpen,
  onClose,
  onSelectSpec,
  onCopied,
}: SpecLibraryModalProps) {
  const navigate = useNavigate();
  const generateLocalePath = useGenerateLocalePath();
  const [searchTerm, setSearchTerm] = useState("");
  const [categoryFilters, setCategoryFilters] = useState<Array<"strategies" | "templates" | "catalog">>([
    "strategies",
    "templates",
    "catalog",
  ]);
  const [schemaFilters, setSchemaFilters] = useState<Array<"v3" | "legacy">>(DEFAULT_SCHEMA_FILTERS);
  const [inspectingJsonSpec, setInspectingJsonSpec] = useState<BacktestSpecSummary | null>(null);
  /** The strategy whose copy is being named, and the save each "Create copy" repeats. */
  const [copying, setCopying] = useState<{ name: string; save: (name: string) => Promise<string> } | null>(null);
  const queryClient = useQueryClient();
  const focusReturn = useFocusReturn();
  const inspectorFocusReturn = useFocusReturn();
  /** The library closed on a copy, so focus goes to the page that shows it, not to the opener. */
  const openedCopy = useRef(false);

  const toggleCategoryFilter = (filter: "strategies" | "templates" | "catalog", checked: boolean) => {
    setCategoryFilters((current) =>
      checked ? [...new Set([...current, filter])] : current.filter((value) => value !== filter),
    );
  };
  const toggleSchemaFilter = (filter: "v3" | "legacy", checked: boolean) => {
    setSchemaFilters((current) =>
      checked ? [...new Set([...current, filter])] : current.filter((value) => value !== filter),
    );
  };
  const resetFilters = () => {
    setSearchTerm("");
    setCategoryFilters(["strategies", "templates", "catalog"]);
    setSchemaFilters(DEFAULT_SCHEMA_FILTERS);
  };

  const catalogQuery = useQuery({
    queryKey: ["catalog-templates", "strategy", "studio-working"],
    queryFn: () => fetchCatalogTemplates({ kind: "strategy", status: "active" }),
    enabled: isOpen,
  });

  const chSpecsQuery = useQuery({
    queryKey: ["strategy-specs-library"],
    queryFn: () => fetchBacktestSpecs({ limit: 200 }),
    enabled: isOpen,
    staleTime: 15_000,
  });

  const catalogSpecs: BacktestSpecSummary[] = useMemo(
    () =>
      (catalogQuery.data ?? [])
        .filter((row) =>
          (STUDIO_STRATEGY_TEMPLATE_IDS as readonly string[]).includes(row.id),
        )
        .map((row) => ({
          ir_id: `catalog:${row.id}`,
          title: row.label,
          // The catalog's description and notes are written for developers (runtime fields,
          // gate names): a card shows its plain summary instead (issue #471).
          notes: "",
          category: "catalog",
          is_system: true,
          is_template: true,
          catalog_template_id: row.id,
          has_pipeline: true,
          // Catalog templates are schema 2 presets (ADR 0025).
          schema_status: "legacy",
        })),
    [catalogQuery.data],
  );

  const allSpecs = useMemo(() => {
    const ch = (chSpecsQuery.data ?? []).filter(
      // Drop legacy is_system builtins if any still appear; catalog seed is separate.
      (s) => !s.is_system,
    );
    const seen = new Set(ch.map((s) => s.ir_id));
    const merged = [...ch];
    for (const c of catalogSpecs) {
      if (!seen.has(c.ir_id)) merged.push(c);
    }
    return merged;
  }, [chSpecsQuery.data, catalogSpecs]);

  // Counts for the library filters
  const counts = useMemo(() => {
    let catalog = 0;
    let templates = 0;
    let strategies = 0;
    let v3 = 0;
    let legacy = 0;

    for (const s of allSpecs) {
      if (s.is_system || s.catalog_template_id) {
        catalog++;
      } else if (s.is_template) {
        templates++;
      } else {
        strategies++;
      }

      if (s.schema_status === "v3") {
        v3++;
      } else {
        legacy++;
      }
    }

    return { total: allSpecs.length, catalog, templates, strategies, v3, legacy };
  }, [allSpecs]);

  // Filtered specs list
  const filteredSpecs = useMemo(() => {
    return allSpecs.filter((s) => {
      const category = s.is_system || s.catalog_template_id
        ? "catalog"
        : s.is_template
          ? "templates"
          : "strategies";
      if (!categoryFilters.includes(category)) return false;

      const isV3 = s.schema_status === "v3";
      if (!schemaFilters.includes(isV3 ? "v3" : "legacy")) return false;

      if (searchTerm.trim()) {
        const query = searchTerm.toLowerCase();
        const matchable = [s.title, s.notes, describeTrades(s), ...(s.symbols ?? [])]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();

        if (!matchable.includes(query)) return false;
      }

      return true;
    });
  }, [allSpecs, categoryFilters, schemaFilters, searchTerm]);

  const activeFilterCount =
    (categoryFilters.length < 3 ? 1 : 0) +
    (schemaFilters.join() !== DEFAULT_SCHEMA_FILTERS.join() ? 1 : 0);
  const categoryFilterSummary = categoryFilters.length === 3
    ? "All types"
    : categoryFilters.length === 0
      ? "No types"
      : categoryFilters.map((filter) => ({ strategies: "Strategies", templates: "Templates", catalog: "Catalog" })[filter]).join(", ");
  // The subtitle says what the current filters hide (issue #471).
  const legacyShown = schemaFilters.includes("legacy");
  const v3Shown = schemaFilters.includes("v3");
  const subtitle = !v3Shown && !legacyShown
    ? "Every strategy is hidden: turn on Version 3 or Legacy under Filters."
    : !v3Shown
      ? "Older strategies saved before version 3, read-only. Turn on Version 3 under Filters to see the ones you can edit."
      : legacyShown
      ? "Open a strategy to edit it, or copy it to start a new one. Older strategies saved before version 3 are read-only."
      : "Open a strategy to edit it, or copy it to start a new one. Older strategies saved before version 3 are hidden; turn on Legacy under Filters to see them.";
  return (
    <Dialog open={isOpen} onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        size="full"
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          openedCopy.current = false;
          focusReturn.onOpenAutoFocus();
          // The dialog itself, so a screen reader says its title and the next Tab is its first control (#1412).
          (event.currentTarget as HTMLElement).focus();
        }}
        onCloseAutoFocus={(event) => {
          if (!openedCopy.current) return focusReturn.onCloseAutoFocus(event);
          event.preventDefault();
          focusPage();
        }}
        className="flex h-[calc(100dvh-2rem)] max-h-[calc(100dvh-2rem)] w-[calc(100vw-1rem)] max-w-6xl min-h-0 flex-col gap-0 overflow-hidden rounded-xl p-0 sm:h-[92dvh] sm:max-h-[92dvh]"
      >
        {/* Modal Header */}
        <DialogHeader className="flex shrink-0 flex-row items-start justify-between gap-3 border-b border-line bg-surface-raised px-4 py-3 pr-12 sm:pl-6 sm:py-4">
          <div className="flex min-w-0 items-start gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-accent/15 border border-accent/30 text-accent font-bold">
              📚
            </div>
            <div className="min-w-0">
              <DialogTitle className="flex flex-wrap items-center gap-2 text-base font-bold text-ink">
                Strategies
                {chSpecsQuery.data ? (
                  <span
                    data-testid="library-count"
                    title={`${filteredSpecs.length} shown of ${allSpecs.length}`}
                    className="rounded-full bg-surface-sunk border border-line px-2 py-0.5 text-[10px] font-mono text-ink-muted"
                  >
                    {filteredSpecs.length} / {allSpecs.length}
                  </span>
                ) : null}
              </DialogTitle>
              <DialogDescription className="mt-1 text-[11.5px] text-ink-muted">
                {subtitle}
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        {/* Filter & Search Bar */}
        <div className="shrink-0 border-b border-line/60 bg-surface-sunk/60 px-3 py-2 sm:px-6">
          <div className="flex w-full min-w-0 flex-wrap items-center gap-2">
            <div className="relative min-w-[12rem] flex-1 basis-52">
              <Input
                type="text"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                aria-label="Search strategies"
                placeholder="Search by name or ticker"
                className="h-10 w-full pl-8 font-mono text-xs"
              />
              <span aria-hidden="true" className="pointer-events-none absolute left-2.5 top-3 text-xs text-muted-foreground">🔍</span>
              {searchTerm ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={() => setSearchTerm("")}
                  aria-label="Clear search"
                  className="absolute right-1 top-1 h-8 w-8"
                >
                  ✕
                </Button>
              ) : null}
            </div>

            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button type="button" variant="outline" className="h-10 shrink-0 gap-2 px-3 text-xs">
                  Filters{activeFilterCount ? ` · ${activeFilterCount}` : ""}
                  <span aria-hidden="true" className="text-ink-muted">▾</span>
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="max-h-[min(70dvh,28rem)] w-64 overflow-y-auto">
                <DropdownMenuLabel className="text-[10px] uppercase tracking-wide text-ink-muted">Type</DropdownMenuLabel>
                <DropdownMenuCheckboxItem checked={categoryFilters.includes("strategies")} onSelect={(event) => event.preventDefault()} onCheckedChange={(checked) => toggleCategoryFilter("strategies", checked)}>
                  Strategies <span className="ml-auto text-[10px] text-ink-muted">{counts.strategies}</span>
                </DropdownMenuCheckboxItem>
                <DropdownMenuCheckboxItem checked={categoryFilters.includes("templates")} onSelect={(event) => event.preventDefault()} onCheckedChange={(checked) => toggleCategoryFilter("templates", checked)}>
                  Templates <span className="ml-auto text-[10px] text-ink-muted">{counts.templates}</span>
                </DropdownMenuCheckboxItem>
                <DropdownMenuCheckboxItem checked={categoryFilters.includes("catalog")} onSelect={(event) => event.preventDefault()} onCheckedChange={(checked) => toggleCategoryFilter("catalog", checked)}>
                  Catalog <span className="ml-auto text-[10px] text-ink-muted">{counts.catalog}</span>
                </DropdownMenuCheckboxItem>
                <DropdownMenuSeparator />
                <DropdownMenuLabel className="text-[10px] uppercase tracking-wide text-ink-muted">Schema</DropdownMenuLabel>
                <DropdownMenuCheckboxItem checked={schemaFilters.includes("v3")} onSelect={(event) => event.preventDefault()} onCheckedChange={(checked) => toggleSchemaFilter("v3", checked)}>
                  Version 3 <span className="ml-auto text-[10px] text-ink-muted">{counts.v3}</span>
                </DropdownMenuCheckboxItem>
                <DropdownMenuCheckboxItem checked={schemaFilters.includes("legacy")} onSelect={(event) => event.preventDefault()} onCheckedChange={(checked) => toggleSchemaFilter("legacy", checked)}>
                  Legacy <span className="ml-auto text-[10px] text-ink-muted">{counts.legacy}</span>
                </DropdownMenuCheckboxItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={resetFilters} className="text-xs">Reset filters</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <span className="hidden min-w-0 text-[10px] text-ink-muted lg:inline" aria-live="polite">
              {categoryFilterSummary} · {schemaFilters.length === 2 ? "Any schema" : schemaFilters.length === 0 ? "No schema" : schemaFilters.map((f) => (f === "v3" ? "Version 3" : "Legacy")).join(", ")}
            </span>
          </div>
        </div>

        {/* Spec Grid / Card List */}
        <div
          data-testid="strategy-library-results"
          className="min-h-0 flex-1 touch-pan-y overflow-x-hidden overflow-y-auto overscroll-y-contain bg-surface/50 p-3 sm:p-6"
          style={{ WebkitOverflowScrolling: "touch" }}
        >
          {catalogQuery.isError && schemaFilters.includes("legacy") ? (
            <div className="mb-3">
              <PanelState
                size="inline"
                testId="library-catalog-error"
                status={{
                  kind: "failed",
                  what: "the schema 2 templates",
                  error: catalogQuery.error,
                  retrying: catalogQuery.isFetching,
                  onRetry: () => void catalogQuery.refetch(),
                }}
              />
            </div>
          ) : null}
          {chSpecsQuery.isError && !chSpecsQuery.data ? (
            <PanelState
              size="inline"
              testId="library-error"
              status={{
                kind: "failed",
                what: "your saved strategies",
                error: chSpecsQuery.error,
                retrying: chSpecsQuery.isFetching,
                onRetry: () => void chSpecsQuery.refetch(),
              }}
            />
          ) : chSpecsQuery.isPending ? (
            <div className="flex h-64">
              <PanelState
                testId="library-pending"
                status={{ kind: "loading", what: "your saved strategies", onRetry: () => void chSpecsQuery.refetch() }}
              />
            </div>
          ) : filteredSpecs.length === 0 ? (
            <div className="flex h-64 rounded-xl border border-dashed border-line bg-surface-raised/40">
              <PanelState
                testId="library-empty"
                status={
                  allSpecs.length === 0
                    ? { kind: "empty", text: "No saved strategies yet.", next: { label: "Close the library", onClick: onClose } }
                    : { kind: "empty", text: "No strategies match these filters.", next: { label: "Reset the filters", onClick: resetFilters } }
                }
              />
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
              {filteredSpecs.map((spec) => {
                const blocked = legacyBlockReason(spec);
                return (
                  <div
                    key={spec.ir_id}
                    data-testid="library-row"
                    aria-label={spec.title}
                    className={`flex flex-col justify-between rounded-xl border border-line p-3 transition-all sm:p-4 group ${blocked ? "bg-surface-sunk/60" : "bg-surface-raised/80 hover:border-accent/50 hover:shadow-lg"}`}
                  >
                    <div>
                      <div className="mb-1 flex flex-wrap items-center gap-1.5">
                        {kindLabel(spec) ? (
                          <span className="rounded border border-sky-500/30 bg-sky-500/15 px-1.5 py-0.5 text-[9.5px] font-semibold text-sky-400">
                            {kindLabel(spec)}
                          </span>
                        ) : null}
                        {spec.is_shared ? (
                          <span className="rounded bg-muted px-1.5 py-0.5 text-[9.5px] font-semibold text-muted-foreground">
                            Shared · copy to edit
                          </span>
                        ) : null}
                        {spec.schema_status === "v3" ? (
                          <span className="rounded border border-emerald-500/25 bg-emerald-500/10 px-1.5 py-0.5 text-[9.5px] font-medium text-emerald-400">
                            Version 3
                          </span>
                        ) : (
                          <span className="rounded border border-amber-500/25 bg-amber-500/10 px-1.5 py-0.5 text-[9.5px] font-medium text-amber-400">
                            {spec.catalog_template_id ? "Older template · read-only" : "Older strategy · read-only"}
                          </span>
                        )}
                      </div>

                      {/* The full name, wrapped: never cut off (issue #471). */}
                      <h3
                        data-testid="library-row-name"
                        className="font-semibold text-[13.5px] leading-snug text-ink [overflow-wrap:anywhere] group-hover:text-accent transition-colors"
                      >
                        {spec.title}
                      </h3>
                      {describeSaved(spec) ? (
                        <p className="mt-0.5 text-[10.5px] text-ink-faint">{describeSaved(spec)}</p>
                      ) : null}

                      <p data-testid="library-row-trades" className="mt-2 text-[11.5px] text-ink">
                        {describeTrades(spec)}
                      </p>
                      {spec.notes ? (
                        <p className="mt-1 mb-3 line-clamp-2 text-[11.5px] text-ink-muted" title={spec.notes}>
                          {spec.notes}
                        </p>
                      ) : (
                        <div className="mb-3" />
                      )}
                      {blocked ? (
                        <p data-testid="legacy-reason" className="mb-3 rounded border border-amber-500/25 bg-amber-500/10 px-2 py-1 text-[11px] text-amber-400">
                          {blocked}
                        </p>
                      ) : null}
                    </div>

                    {/* Action Buttons */}
                    <div className="pt-2 border-t border-line/60 flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <Button
                          type="button"
                          onClick={() => {
                            if (spec.algorithm_json) {
                              setInspectingJsonSpec(spec);
                            } else if (spec.ir_id && !spec.catalog_template_id) {
                              void fetchBacktestSpecDetail(spec.ir_id)
                                .then((detail) =>
                                  setInspectingJsonSpec(detail as unknown as BacktestSpecSummary),
                                )
                                .catch(() => setInspectingJsonSpec(spec));
                            } else {
                              setInspectingJsonSpec(spec);
                            }
                          }}
                          variant="outline"
                          className="rounded border border-line bg-surface-sunk px-2 py-1 text-[11px] font-medium text-ink hover:bg-surface hover:border-accent/40 transition-colors"
                          title="Show this strategy's id and saved document"
                        >
                          Details
                        </Button>

                        {onCopied ? (
                        <Button
                          type="button"
                          onClick={() => {
                            if (blocked) return;
                            // The server gives a strategy with no name its ID as its title.
                            setCopying({ name: spec.title === spec.ir_id ? "" : spec.title, save: startCopy(spec.ir_id) });
                          }}
                          disabled={Boolean(blocked)}
                          variant="outline"
                          className="rounded border border-line bg-surface-sunk px-2 py-1 text-[11px] font-medium text-ink hover:bg-surface hover:border-accent/40 transition-colors"
                          title={blocked ?? "Name a copy and open it"}
                        >
                          Copy
                        </Button>
                        ) : null}

                        {!spec.catalog_template_id && (
                          <Button
                            type="button"
                            onClick={() => {
                              navigate(generateLocalePath(`backtests?ir_id=${encodeURIComponent(spec.ir_id)}`));
                              onClose();
                            }}
                            variant="outline"
                            className="rounded border border-line bg-surface-sunk px-2 py-1 text-[11px] font-medium text-ink hover:bg-surface hover:border-accent/40 transition-colors flex items-center gap-1"
                            title="Show this strategy's backtest runs"
                          >
                            Runs
                          </Button>
                        )}
                      </div>

                      <Button
                        type="button"
                        onClick={() => {
                          if (blocked) return;
                          onSelectSpec(spec);
                          onClose();
                        }}
                        disabled={Boolean(blocked)}
                        title={blocked ?? undefined}
                        variant="default"
                        className="rounded-lg bg-accent text-accent-foreground px-3.5 py-1.5 text-xs font-semibold hover:opacity-90 shadow-sm transition-all"
                      >
                        Open
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </DialogContent>

      <NameCopyDialog
        sourceName={isOpen && copying ? copying.name : null}
        note="The copy is saved as a new strategy and opens in the editor. The original doesn't change."
        onCancel={() => setCopying(null)}
        onCreate={async (name) => {
          if (!copying) return;
          let newId: string;
          try {
            newId = await copying.save(name);
          } finally {
            // A save that failed for want of an answer may have arrived: Cancel shows it in the list.
            void queryClient.invalidateQueries({ queryKey: ["strategy-specs-library"] });
          }
          openedCopy.current = true;
          setCopying(null);
          onClose();
          onCopied?.(newId);
        }}
      />

      {/* JSON Inspector Slide-over / Modal */}
      {isOpen && inspectingJsonSpec ? (
        <Dialog open onOpenChange={(open) => !open && setInspectingJsonSpec(null)}>
          <DialogContent size="lg" className="flex max-h-[88dvh] flex-col overflow-hidden p-0" {...inspectorFocusReturn}>
            <DialogHeader className="border-b px-4 py-3 pr-12 sm:pl-5">
              <DialogTitle className="text-sm [overflow-wrap:anywhere]">
                {inspectingJsonSpec.title}
              </DialogTitle>
              <DialogDescription asChild>
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="text-ink-muted">ID</span>
                  <IdBadge kind="strategy" id={inspectingJsonSpec.ir_id} />
                  {describeSaved(inspectingJsonSpec) ? (
                    <span className="text-ink-faint">{describeSaved(inspectingJsonSpec)}</span>
                  ) : null}
                </div>
              </DialogDescription>
            </DialogHeader>

            <div className="min-h-0 flex-1 overflow-auto bg-muted/40 p-4 font-mono text-xs leading-relaxed">
              <pre className="whitespace-pre-wrap break-words">
                {inspectingJsonSpec.algorithm_json
                  ? JSON.stringify(JSON.parse(inspectingJsonSpec.algorithm_json), null, 2)
                  : "Nothing is saved for this strategy yet."}
              </pre>
            </div>

            <DialogFooter className="flex-col-reverse items-stretch gap-2 border-t px-4 py-3 sm:flex-row sm:items-center sm:justify-between sm:px-5">
              <CopyIdBadge
                id={inspectingJsonSpec.algorithm_json || ""}
                label="Copy the saved document"
                truncate={false}
              />
              <Button
                type="button"
                disabled={Boolean(legacyBlockReason(inspectingJsonSpec))}
                title={legacyBlockReason(inspectingJsonSpec) ?? undefined}
                onClick={() => {
                  if (legacyBlockReason(inspectingJsonSpec)) return;
                  onSelectSpec(inspectingJsonSpec);
                  setInspectingJsonSpec(null);
                  onClose();
                }}
                variant="default"
                className="shrink-0 rounded-lg bg-accent text-accent-foreground px-4 py-1.5 text-xs font-semibold hover:opacity-90"
              >
                Open this strategy
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      ) : null}
    </Dialog>
  );
}
