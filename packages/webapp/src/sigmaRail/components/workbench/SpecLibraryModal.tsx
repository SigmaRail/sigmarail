import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useGenerateLocalePath } from "@sb/webapp-core/hooks";
import { fetchBacktestSpecDetail, fetchBacktestSpecs } from "../../api/backtests";
import { fetchCatalogTemplates } from "../../api/strategy";
import type { BacktestSpecSummary } from "../../types";
import { CopyIdBadge } from "../CopyIdBadge";
import { RequestError, RequestPending } from "../RequestState";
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
  /** Clone: copy to a new ir_id and open. */
  onDuplicateSpec: (spec: BacktestSpecSummary) => void;
}

export function SpecLibraryModal({
  isOpen,
  onClose,
  onSelectSpec,
  onDuplicateSpec,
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
  const [alphaFilters, setAlphaFilters] = useState<string[] | null>(null);
  const [inspectingJsonSpec, setInspectingJsonSpec] = useState<BacktestSpecSummary | null>(null);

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
  const toggleAlphaFilter = (filter: string, checked: boolean) => {
    setAlphaFilters((current) => {
      const selected = current ?? alphaModels;
      const next = checked
        ? [...new Set([...selected, filter])]
        : selected.filter((value) => value !== filter);
      return next.length === alphaModels.length ? null : next;
    });
  };
  const resetFilters = () => {
    setSearchTerm("");
    setCategoryFilters(["strategies", "templates", "catalog"]);
    setSchemaFilters(DEFAULT_SCHEMA_FILTERS);
    setAlphaFilters(null);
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
          notes: [row.description, row.why, row.how].filter(Boolean).join(" "),
          category: "catalog",
          is_system: true,
          is_template: true,
          alpha_type: "SigmaRailScreenerAlphaModel",
          universe_type: "SigmaRailClickHouseUniverseSelection",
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

  // Extract unique alpha models for filtering
  const alphaModels = useMemo(() => {
    const s = new Set<string>();
    for (const spec of allSpecs) {
      if (spec.alpha_type) s.add(spec.alpha_type);
    }
    return Array.from(s).sort();
  }, [allSpecs]);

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

      if (alphaFilters !== null && !alphaFilters.includes(s.alpha_type ?? "")) return false;

      if (searchTerm.trim()) {
        const query = searchTerm.toLowerCase();
        const matchable = [
          s.title,
          s.ir_id,
          s.notes,
          s.category,
          s.alpha_type,
          s.universe_type,
          ...(s.symbols ?? []),
        ]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();

        if (!matchable.includes(query)) return false;
      }

      return true;
    });
  }, [allSpecs, categoryFilters, schemaFilters, alphaFilters, searchTerm]);

  const activeFilterCount =
    (categoryFilters.length < 3 ? 1 : 0) +
    (schemaFilters.join() !== DEFAULT_SCHEMA_FILTERS.join() ? 1 : 0) +
    (alphaFilters !== null ? 1 : 0);
  const categoryFilterSummary = categoryFilters.length === 3
    ? "All types"
    : categoryFilters.length === 0
      ? "No types"
      : categoryFilters.map((filter) => ({ strategies: "Strategies", templates: "Templates", catalog: "Catalog" })[filter]).join(", ");
  if (!isOpen) return null;

  return (
    <Dialog open={isOpen} onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        size="full"
        onOpenAutoFocus={(event) => event.preventDefault()}
        className="flex h-[calc(100dvh-2rem)] max-h-[calc(100dvh-2rem)] w-[calc(100vw-1rem)] max-w-6xl min-h-0 flex-col gap-0 overflow-hidden rounded-xl p-0 sm:h-[92dvh] sm:max-h-[92dvh]"
      >
        {/* Modal Header */}
        <DialogHeader className="flex shrink-0 flex-row items-start justify-between gap-3 border-b border-line bg-surface-raised px-4 py-3 pr-12 sm:px-6 sm:py-4">
          <div className="flex min-w-0 items-start gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-accent/15 border border-accent/30 text-accent font-bold">
              📚
            </div>
            <div className="min-w-0">
              <DialogTitle className="flex flex-wrap items-center gap-2 text-base font-bold text-ink">
                Strategies
                <span className="rounded-full bg-surface-sunk border border-line px-2 py-0.5 text-[10px] font-mono text-ink-muted">
                  {filteredSpecs.length} / {allSpecs.length}
                </span>
              </DialogTitle>
              <DialogDescription className="mt-1 text-[11.5px] text-ink-muted">
                Open a strategy to edit it, or copy it to start a new one. Older schema 2 items are hidden; turn on Legacy under Filters to see them.
              </DialogDescription>
            </div>
          </div>

          <div className="hidden items-center gap-2 sm:flex">
            <Button
              type="button"
              onClick={onClose}
              variant="outline"
              className="rounded-lg border border-line bg-surface-sunk px-3 py-1.5 text-xs font-semibold text-ink hover:bg-surface-raised hover:border-accent/40 transition-colors"
            >
              Close (Esc)
            </Button>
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
                placeholder="Search by name, ticker or model"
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
                <DropdownMenuLabel className="text-[10px] uppercase tracking-wide text-ink-muted">Alpha model</DropdownMenuLabel>
                {alphaModels.map((model) => (
                  <DropdownMenuCheckboxItem
                    key={model}
                    checked={alphaFilters === null || alphaFilters.includes(model)}
                    onSelect={(event) => event.preventDefault()}
                    onCheckedChange={(checked) => toggleAlphaFilter(model, checked)}
                  >
                    <span className="truncate">{model}</span>
                  </DropdownMenuCheckboxItem>
                ))}
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={resetFilters} className="text-xs">Reset filters</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <span className="hidden min-w-0 text-[10px] text-ink-muted lg:inline" aria-live="polite">
              {categoryFilterSummary} · {schemaFilters.length === 2 ? "Any schema" : schemaFilters.length === 0 ? "No schema" : schemaFilters.map((f) => (f === "v3" ? "Version 3" : "Legacy")).join(", ")} · {alphaFilters === null ? "All alpha models" : `${alphaFilters.length} alpha models`}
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
              <RequestError
                testId="library-catalog-error"
                what="Could not load the schema 2 templates"
                error={catalogQuery.error}
                retrying={catalogQuery.isFetching}
                onRetry={() => void catalogQuery.refetch()}
              />
            </div>
          ) : null}
          {chSpecsQuery.isError && !chSpecsQuery.data ? (
            <RequestError
              testId="library-error"
              what="Could not load strategies"
              error={chSpecsQuery.error}
              retrying={chSpecsQuery.isFetching}
              onRetry={() => void chSpecsQuery.refetch()}
            />
          ) : chSpecsQuery.isPending ? (
            <div className="flex h-64 items-center justify-center">
              <RequestPending
                testId="library-pending"
                label="Loading strategies…"
                slowLabel="Still waiting for the server to list the saved strategies."
              />
            </div>
          ) : filteredSpecs.length === 0 ? (
            <div className="flex h-64 flex-col items-center justify-center gap-3 text-center border border-dashed border-line rounded-xl bg-surface-raised/40 p-8">
              <span className="text-3xl">🔍</span>
              <p className="text-sm font-semibold text-ink">
                {allSpecs.length === 0 ? "No strategies yet" : "No strategies match"}
              </p>
              <p className="text-xs text-ink-muted max-w-md">
                {allSpecs.length === 0
                  ? "Close the library and start a new strategy."
                  : "Try another search, or change the filters."}
              </p>
              {searchTerm || categoryFilters.length !== 3 || schemaFilters.join() !== DEFAULT_SCHEMA_FILTERS.join() || alphaFilters !== null ? (
                <Button
                  type="button"
                  onClick={resetFilters}
                variant="outline"
                  className="rounded-md border border-line bg-surface px-3 py-1.5 text-xs font-semibold text-ink hover:bg-surface-raised"
                >
                  Reset Filters
                </Button>
              ) : null}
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
                      {/* Top Badges & Title */}
                      <div className="flex items-start justify-between gap-2 mb-2">
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1.5 flex-wrap mb-1">
                            {spec.is_system ? (
                              <span className="rounded bg-sky-500/15 border border-sky-500/30 px-1.5 py-0.5 text-[9.5px] font-semibold text-sky-400 uppercase tracking-wide">
                                🌟 System Template
                              </span>
                            ) : spec.is_template ? (
                              <span className="rounded bg-emerald-500/15 border border-emerald-500/30 px-1.5 py-0.5 text-[9.5px] font-semibold text-emerald-400 uppercase tracking-wide">
                                💾 Saved Template
                              </span>
                            ) : (
                              <span className="rounded bg-surface-sunk border border-line px-1.5 py-0.5 text-[9.5px] font-semibold text-ink-muted uppercase tracking-wide">
                                ⚙️ Custom Spec
                              </span>
                            )}
                            {spec.is_shared ? (
                              <span className="rounded bg-muted px-1.5 py-0.5 text-[9.5px] font-semibold uppercase tracking-wide text-muted-foreground">
                                Shared · fork to edit
                              </span>
                            ) : null}

                            {/* Schema Version Badge */}
                            {spec.schema_status === "v3" ? (
                              <span className="rounded bg-emerald-500/10 border border-emerald-500/25 px-1.5 py-0.5 text-[9.5px] font-medium text-emerald-400">
                                Version 3
                              </span>
                            ) : spec.catalog_template_id ? (
                              <span
                                className="rounded bg-amber-500/10 border border-amber-500/25 px-1.5 py-0.5 text-[9.5px] font-medium text-amber-400"
                                title="Schema 2 preset; schema 2 gets no fixes (ADR 0025)"
                              >
                                Schema 2 template
                              </span>
                            ) : (
                              <span
                                className="rounded bg-amber-500/10 border border-amber-500/25 px-1.5 py-0.5 text-[9.5px] font-medium text-amber-400"
                                title="Stored before version 3; kept as read-only history (ADR 0025)"
                              >
                                Legacy · read-only
                              </span>
                            )}

                            {spec.category ? (
                              <span className="rounded bg-purple-500/10 border border-purple-500/20 px-1.5 py-0.5 text-[9.5px] font-medium text-purple-300">
                                {spec.category}
                              </span>
                            ) : null}
                          </div>

                          <h3 className="font-semibold text-[13.5px] text-ink group-hover:text-accent transition-colors truncate">
                            {spec.title}
                          </h3>

                          {/* Metadata row: Hash & Date */}
                          <div className="flex items-center gap-2 mt-0.5 mb-1 text-[10px] text-ink-muted font-mono">
                            {spec.ir_content_hash ? (
                              <span
                                className="rounded bg-surface-sunk border border-line px-1.5 py-0.2 text-[9.5px] text-ink-muted"
                                title={`Immutable Content Hash: ${spec.ir_content_hash}`}
                              >
                                #{spec.ir_content_hash.slice(0, 8)}
                              </span>
                            ) : null}
                            {spec.created_at ? (
                              <span className="text-ink-faint text-[9.5px]">
                                {spec.created_at.slice(0, 10)}
                              </span>
                            ) : null}
                          </div>
                        </div>

                        <CopyIdBadge
                          id={spec.ir_id}
                          label="IR"
                          head={6}
                          tail={4}
                          sqlQuery={`SELECT * FROM strategy_algorithm_specs FINAL WHERE ir_id = '${spec.ir_id}'`}
                        />
                      </div>

                      {/* Notes / Description */}
                      <p className="text-[11.5px] text-ink-muted line-clamp-2 mb-3 min-h-[32px]">
                        {spec.notes || "No description."}
                      </p>
                      {blocked ? (
                        <p data-testid="legacy-reason" className="mb-3 rounded border border-amber-500/25 bg-amber-500/10 px-2 py-1 text-[11px] text-amber-400">
                          {blocked}
                        </p>
                      ) : null}

                      {/* 5-Slot Pipeline Mini-Tags */}
                      <div className="space-y-1.5 rounded-lg border border-line/60 bg-surface-sunk/60 p-2.5 text-[11px] mb-3">
                        <div className="flex items-center justify-between text-ink-muted">
                          <span className="text-[10px] text-ink-faint font-semibold uppercase">Alpha</span>
                          <span className="font-mono text-ink font-medium truncate max-w-[170px]">
                            {spec.alpha_type || "—"}
                          </span>
                        </div>

                        <div className="flex items-center justify-between text-ink-muted">
                          <span className="text-[10px] text-ink-faint font-semibold uppercase">Universe</span>
                          <span className="font-mono text-ink font-medium truncate max-w-[170px]">
                            {spec.universe_type || "—"}
                          </span>
                        </div>

                        <div className="flex items-center justify-between text-ink-muted">
                          <span className="text-[10px] text-ink-faint font-semibold uppercase">Risk</span>
                          <span className="font-mono text-ink font-medium truncate max-w-[170px]">
                            {spec.risk_type || "—"}
                          </span>
                        </div>

                        {spec.screener_summary?.has_screener ? (
                          <div className="mt-1 pt-1 border-t border-line/40 flex items-center justify-between text-[10.5px] text-accent">
                            <span className="font-medium">🎯 Embedded Screener:</span>
                            <span className="font-mono">
                              {spec.screener_summary.rules_count} rules · Top {spec.screener_summary.limit_per_day || 50}
                            </span>
                          </div>
                        ) : null}
                      </div>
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
                          title="View JSON AST"
                        >
                          JSON
                        </Button>

                        <Button
                          type="button"
                          onClick={() => {
                            if (blocked) return;
                            onDuplicateSpec(spec);
                            onClose();
                          }}
                          disabled={Boolean(blocked)}
                          variant="outline"
                          className="rounded border border-line bg-surface-sunk px-2 py-1 text-[11px] font-medium text-ink hover:bg-surface hover:border-accent/40 transition-colors"
                          title={blocked ?? "Copy it to a new strategy and open the copy"}
                        >
                          Copy
                        </Button>

                        {!spec.catalog_template_id && (
                          <Button
                            type="button"
                            onClick={() => {
                              navigate(generateLocalePath(`backtests?ir_id=${encodeURIComponent(spec.ir_id)}`));
                              onClose();
                            }}
                            variant="outline"
                            className="rounded border border-line bg-surface-sunk px-2 py-1 text-[11px] font-medium text-ink hover:bg-surface hover:border-accent/40 transition-colors flex items-center gap-1"
                            title="Filter Backtest Runs on this Strategy Spec"
                          >
                            <span>📊</span> Runs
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

      {/* JSON Inspector Slide-over / Modal */}
      {inspectingJsonSpec ? (
        <Dialog open onOpenChange={(open) => !open && setInspectingJsonSpec(null)}>
          <DialogContent size="lg" className="flex max-h-[88dvh] flex-col overflow-hidden p-0">
            <DialogHeader className="border-b px-4 py-3 sm:px-5">
              <DialogTitle className="break-all font-mono text-sm">
                {inspectingJsonSpec.title}
              </DialogTitle>
              <DialogDescription className="break-all font-mono text-xs">
                {inspectingJsonSpec.ir_id}
              </DialogDescription>
            </DialogHeader>

            <div className="min-h-0 flex-1 overflow-auto bg-muted/40 p-4 font-mono text-xs leading-relaxed">
              <pre className="whitespace-pre-wrap break-words">
                {inspectingJsonSpec.algorithm_json
                  ? JSON.stringify(JSON.parse(inspectingJsonSpec.algorithm_json), null, 2)
                  : "// No JSON payload stored for this spec"}
              </pre>
            </div>

            <DialogFooter className="flex-col-reverse items-stretch gap-2 border-t px-4 py-3 sm:flex-row sm:items-center sm:justify-between sm:px-5">
              <CopyIdBadge
                id={inspectingJsonSpec.algorithm_json || ""}
                label="Copy Full Spec JSON"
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
                className="rounded-lg bg-accent text-accent-foreground px-4 py-1.5 text-xs font-semibold hover:opacity-90"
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
