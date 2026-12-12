import { useEffect, useMemo, useState } from "react";
import type { BacktestRunSummary } from "../types";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Input } from "@sb/webapp-core/components/ui/input";
import { Checkbox } from "@sb/webapp-core/components/forms/checkbox";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@sb/webapp-core/components/ui/select";

function FilterSelect({
  label,
  value,
  onValueChange,
  options,
}: {
  label: string;
  value: string;
  onValueChange: (value: string) => void;
  options: { value: string; label: string }[];
}) {
  return (
    <label className="flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
      <span className="shrink-0">{label}</span>
      <Select value={value} onValueChange={onValueChange}>
        <SelectTrigger className="h-8 min-w-[8rem] max-w-[14rem] px-2 text-xs">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {options.map((option) => <SelectItem key={option.value} value={option.value}>{option.label}</SelectItem>)}
        </SelectContent>
      </Select>
    </label>
  );
}

export type RunFilters = {
  search: string;
  status: string; // 'all' | 'done' | 'running' | 'failed'
  irId?: string; // specific ir_id filter
  alphaType: string; // 'all' or specific alpha type
  universeType: string;
  minSharpe: string; // 'all' | '0' | '0.5' | '1.0' | '1.5'
  returnTier: string; // 'all' | 'positive' | 'high' | 'negative'
  maxDd: string; // 'all' | '0.05' | '0.10' | '0.20'
  minOrders: boolean;
};

export const INITIAL_RUN_FILTERS: RunFilters = {
  search: "",
  status: "all",
  irId: undefined,
  alphaType: "all",
  universeType: "all",
  minSharpe: "all",
  returnTier: "all",
  maxDd: "all",
  minOrders: false,
};

export function RunFilterBar({
  filters,
  onChange,
  runs,
  filteredCount,
  updating = false,
  loading = false,
}: {
  filters: RunFilters;
  onChange: (filters: RunFilters) => void;
  runs: BacktestRunSummary[];
  filteredCount: number;
  /** A new search or filter is loading: the counts shown are the previous list's (#576). */
  updating?: boolean;
  /** The first list hasn't answered yet: no count is known, so none is shown (#874 live check). */
  loading?: boolean;
}) {
  const [advancedFiltersOpen, setAdvancedFiltersOpen] = useState(
    () => typeof window !== "undefined" && window.matchMedia("(min-width: 768px)").matches,
  );

  useEffect(() => {
    const media = window.matchMedia("(min-width: 768px)");
    const syncToViewport = (event: MediaQueryListEvent) => setAdvancedFiltersOpen(event.matches);
    media.addEventListener("change", syncToViewport);
    return () => media.removeEventListener("change", syncToViewport);
  }, []);

  // Extract unique alpha types and universe types from current runs
  const uniqueAlphas = useMemo(() => {
    const set = new Set<string>();
    for (const r of runs) {
      if (r.alpha_type) set.add(r.alpha_type);
    }
    return Array.from(set).sort();
  }, [runs]);

  const uniqueUniverses = useMemo(() => {
    const set = new Set<string>();
    for (const r of runs) {
      if (r.universe_type) set.add(r.universe_type);
    }
    return Array.from(set).sort();
  }, [runs]);

  // Every strategy seen in this list so far: the runs prop is already filtered, so choosing one
  // strategy (or a status) must not drop the others from the choice (#553).
  const [seenSpecs, setSeenSpecs] = useState<Map<string, string>>(() => new Map());
  useEffect(() => {
    setSeenSpecs((prev) => {
      let next: Map<string, string> | null = null;
      for (const r of runs) {
        if (!r.ir_id) continue;
        const title = r.spec_title || r.ir_id;
        if (prev.get(r.ir_id) === title) continue;
        next ??= new Map(prev);
        next.set(r.ir_id, title);
      }
      return next ?? prev;
    });
  }, [runs]);
  const uniqueSpecs = useMemo(
    () => Array.from(seenSpecs.entries()).map(([id, title]) => ({ id, title })),
    [seenSpecs],
  );

  const isFiltered =
    filters.search.trim() !== "" ||
    filters.status !== "all" ||
    (filters.irId != null && filters.irId !== "all") ||
    filters.alphaType !== "all" ||
    filters.universeType !== "all" ||
    filters.minSharpe !== "all" ||
    filters.returnTier !== "all" ||
    filters.maxDd !== "all" ||
    filters.minOrders;

  const advancedFilterCount = [
    filters.alphaType !== "all",
    filters.universeType !== "all",
    filters.minSharpe !== "all",
    filters.returnTier !== "all",
    filters.maxDd !== "all",
    filters.minOrders,
  ].filter(Boolean).length;

  const handleReset = () => onChange(INITIAL_RUN_FILTERS);

  return (
    <div className="flex flex-col gap-3 rounded-lg border bg-card p-3 text-xs">
      {/* Top Search & Status Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        {/* A full row of its own on a narrow screen, with a visible name (#596). */}
        <label className="flex w-full min-w-0 basis-full flex-col gap-1 sm:w-auto sm:flex-1 sm:basis-auto sm:min-w-[200px]">
          <span className="text-[11px] font-medium text-ink-muted">Search runs</span>
          <span className="relative block">
            <Input
              type="text"
              value={filters.search}
              onChange={(e) => onChange({ ...filters, search: e.target.value })}
              placeholder="Run ID or strategy name"
              aria-label="Search runs"
              className="h-9 w-full pr-8 text-sm"
            />
            {filters.search ? (
              <Button
                type="button"
                onClick={() => onChange({ ...filters, search: "" })}
                variant="ghost"
                size="icon"
                aria-label="Clear search"
                className="absolute right-0 top-0 h-9 w-9"
              >
                ✕
              </Button>
            ) : null}
          </span>
        </label>

        {/* Strategy: a primary control, so "my last run of this strategy" is one step (#553). The
            list is newest first, so the top row is the latest run. */}
        {uniqueSpecs.length > 0 ? (
          <FilterSelect
            label="Strategy"
            value={filters.irId ?? "all"}
            onValueChange={(value) => onChange({ ...filters, irId: value === "all" ? undefined : value })}
            options={[{ value: "all", label: `All strategies (${uniqueSpecs.length})` }, ...uniqueSpecs.map((s) => ({ value: s.id, label: s.title }))]}
          />
        ) : null}

        {/* Status Pill Toggles */}
        <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Filter by run status">
          {[
            { id: "all", label: "Any status" },
            { id: "done", label: "Done", dot: "bg-emerald-400" },
            { id: "running", label: "Running", dot: "bg-sky-400 animate-pulse" },
            { id: "failed", label: "Failed", dot: "bg-rose-400" },
          ].map((s) => (
            <Button
              key={s.id}
              type="button"
              onClick={() => onChange({ ...filters, status: s.id })}
              variant={filters.status === s.id ? "secondary" : "ghost"}
              size="sm"
              className="h-8 px-2.5 text-xs"
            >
              {s.label}
            </Button>
          ))}
        </div>

        {/* Filter Count & Reset */}
        <div className="flex items-center gap-2">
            <span className="whitespace-nowrap text-xs text-muted-foreground">
            {/* While the list loads it says so itself; the count shows nothing (#1000). */}
            {loading ? null : (
              <>
                {updating ? "Searching… " : ""}
                {filteredCount} / {runs.length} runs
              </>
            )}
          </span>
          {isFiltered ? (
              <Button
              type="button"
              onClick={handleReset}
                variant="ghost"
                size="sm"
                className="h-8 px-2 text-xs"
            >
                Reset
              </Button>
          ) : null}
        </div>
      </div>

      {/* Secondary facets stay out of the way on phones, while remaining visible on desktop. */}
      <details
        className="group md:contents"
        open={advancedFiltersOpen}
        onToggle={(event) => setAdvancedFiltersOpen(event.currentTarget.open)}
      >
        <summary
          aria-label="Additional backtest filters"
          className="flex min-h-9 cursor-pointer list-none items-center justify-between rounded-md border px-3 text-sm font-medium text-foreground marker:hidden md:hidden"
        >
          <span>More filters{advancedFilterCount ? ` · ${advancedFilterCount} active` : ""}</span>
          <span aria-hidden="true" className="text-muted-foreground transition-transform group-open:rotate-180">⌄</span>
        </summary>
        <div className="mt-2 hidden flex-wrap items-center gap-2 group-open:flex md:mt-0 md:flex">
        {/* Alpha Model Dropdown */}
        {uniqueAlphas.length > 0 ? (
          <FilterSelect
            label="Alpha"
            value={filters.alphaType}
            onValueChange={(alphaType) => onChange({ ...filters, alphaType })}
            options={[{ value: "all", label: `All alphas (${uniqueAlphas.length})` }, ...uniqueAlphas.map((alpha) => ({ value: alpha, label: alpha }))]}
          />
        ) : null}

        {/* Universe Model Dropdown */}
        {uniqueUniverses.length > 0 ? (
          <FilterSelect
            label="Universe"
            value={filters.universeType}
            onValueChange={(universeType) => onChange({ ...filters, universeType })}
            options={[{ value: "all", label: "All universes" }, ...uniqueUniverses.map((universe) => ({ value: universe, label: universe }))]}
          />
        ) : null}

        {/* Min Sharpe Filter */}
        <FilterSelect label="Sharpe at least" value={filters.minSharpe} onValueChange={(minSharpe) => onChange({ ...filters, minSharpe })} options={[
          { value: "all", label: "Any" }, { value: "0", label: "0.0" }, { value: "0.5", label: "0.5" }, { value: "1.0", label: "1.0" }, { value: "1.5", label: "1.5" },
        ]} />

        {/* Return Tier Filter */}
        <FilterSelect label="Total return" value={filters.returnTier} onValueChange={(returnTier) => onChange({ ...filters, returnTier })} options={[
          { value: "all", label: "All returns" }, { value: "positive", label: "Above 0%" }, { value: "high", label: "10% or more" }, { value: "negative", label: "Below 0%" },
        ]} />

        {/* Max DD Filter */}
        <FilterSelect label="Worst drawdown at most" value={filters.maxDd} onValueChange={(maxDd) => onChange({ ...filters, maxDd })} options={[
          { value: "all", label: "Any" }, { value: "0.05", label: "5%" }, { value: "0.10", label: "10%" }, { value: "0.20", label: "20%" },
        ]} />

        {/* Min Orders Toggle */}
        <Checkbox
          className="ml-auto"
          label="Only runs that placed orders"
          checked={filters.minOrders}
          onCheckedChange={(checked) => onChange({ ...filters, minOrders: checked === true })}
        />
        </div>
      </details>
    </div>
  );
}
