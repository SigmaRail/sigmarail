import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Badge } from "@sb/webapp-core/components/ui/badge";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { fetchBacktestSpecDetail, fetchBacktestSpecHead, saveBacktestSpec } from "../../api/backtests";
import { fetchV3Authoring, validateV3Document } from "../../api/strategyV3";
import type { BacktestSpecSummary } from "../../types";
import { SpecLibraryModal } from "../workbench/SpecLibraryModal";
import { StoredStrategyReadOnly } from "../workbench/StoredStrategyReadOnly";
import { V3StrategyEditor } from "./V3StrategyEditor";
import {
  blankV3Document,
  documentForSave,
  isV3Document,
  type V3Diagnostic,
  type V3Document,
} from "./v3Document";

function newStrategyIrId(): string {
  return `strat-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
}

const TAB_KEYS = new Set(["universe", "alpha", "portfolio", "risk", "execution", "settings"]);

export type V3StrategyPanelProps = {
  initialSpec?: BacktestSpecSummary | null;
  /** From `/strategies/:irId`. */
  routeStrategyIrId?: string | null;
  /** Update the address bar when opening or saving a strategy. */
  onNavigateStrategy?: (irId: string | null) => void;
};

/**
 * Studio's strategy page (ADR 0025): version 3 documents are edited slot by slot; every
 * other saved strategy is shown read-only as legacy history.
 */
export function V3StrategyPanel({ initialSpec, routeStrategyIrId, onNavigateStrategy }: V3StrategyPanelProps) {
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const tabParam = searchParams.get("slot") ?? "universe";
  const activeTab = TAB_KEYS.has(tabParam) ? tabParam : "universe";
  const setActiveTab = useCallback(
    (tab: string) => {
      const next = new URLSearchParams(searchParams);
      next.set("slot", tab);
      setSearchParams(next, { replace: true });
    },
    [searchParams, setSearchParams],
  );

  const [loaded, setLoaded] = useState<BacktestSpecSummary | null>(initialSpec ?? null);
  const [doc, setDoc] = useState<V3Document | null>(null);
  const [baseline, setBaseline] = useState<string>("");
  const [diagnostics, setDiagnostics] = useState<V3Diagnostic[] | null>(null);
  const [libraryOpen, setLibraryOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const authoringQuery = useQuery({ queryKey: ["strategy-v3-authoring"], queryFn: fetchV3Authoring, staleTime: Infinity });

  const applyDetail = useCallback((detail: BacktestSpecSummary | null) => {
    setLoaded(detail);
    setError(null);
    if (detail && detail.schema_status === "v3" && isV3Document(detail.spec)) {
      const spec = detail.spec as V3Document;
      const editable: V3Document = {
        ...spec,
        universe: { ...spec.universe, query: { where: null, ...spec.universe.query } },
      };
      setDoc(editable);
      setBaseline(JSON.stringify(documentForSave(editable)));
    } else if (detail) {
      setDoc(null);
      setBaseline("");
    } else {
      const fresh = blankV3Document("Untitled strategy");
      setDoc(fresh);
      setBaseline(JSON.stringify(documentForSave(fresh)));
    }
  }, []);

  // Load from the address bar, or start a new version 3 draft.
  useEffect(() => {
    const id = (routeStrategyIrId || initialSpec?.ir_id || "").trim();
    if (!id) {
      applyDetail(null);
      return;
    }
    let cancelled = false;
    void fetchBacktestSpecDetail(id)
      .then((detail) => {
        if (!cancelled) applyDetail(detail as unknown as BacktestSpecSummary);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Could not load the strategy");
      });
    return () => {
      cancelled = true;
    };
  }, [routeStrategyIrId, initialSpec?.ir_id, applyDetail]);

  const savedDoc = useMemo(() => (doc ? documentForSave(doc) : null), [doc]);
  const savedJson = useMemo(() => (savedDoc ? JSON.stringify(savedDoc) : ""), [savedDoc]);
  const dirty = Boolean(doc) && savedJson !== baseline;
  const isNew = !loaded?.ir_id;

  // Validate as the author edits; diagnostics carry document paths.
  const validateSeq = useRef(0);
  useEffect(() => {
    if (!savedDoc) {
      setDiagnostics(null);
      return;
    }
    const seq = ++validateSeq.current;
    const timer = window.setTimeout(() => {
      void validateV3Document(savedDoc)
        .then((result) => {
          if (seq === validateSeq.current) setDiagnostics(result.diagnostics);
        })
        .catch((err: unknown) => {
          if (seq === validateSeq.current) setError(err instanceof Error ? err.message : "Validation failed");
        });
    }, 400);
    return () => window.clearTimeout(timer);
  }, [savedDoc]);

  // Changes saved elsewhere (SigmaRail MCP, another tab) are offered, never applied over edits.
  const headQuery = useQuery({
    queryKey: ["strategy-head", loaded?.ir_id],
    queryFn: () => fetchBacktestSpecHead(loaded!.ir_id!),
    enabled: Boolean(loaded?.ir_id),
    refetchInterval: 15_000,
  });
  const remoteHash = headQuery.data?.ir_content_hash ?? null;
  const remoteChanged = Boolean(remoteHash && loaded?.ir_content_hash && remoteHash !== loaded.ir_content_hash);

  const reload = useCallback(async () => {
    if (!loaded?.ir_id) return;
    const detail = await fetchBacktestSpecDetail(loaded.ir_id);
    applyDetail(detail as unknown as BacktestSpecSummary);
  }, [loaded?.ir_id, applyDetail]);

  const save = useCallback(async () => {
    if (!savedDoc) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const irId = loaded?.ir_id || newStrategyIrId();
      const saved = await saveBacktestSpec({
        ir_id: irId,
        title: savedDoc.name.trim() || irId,
        spec: savedDoc as unknown as Record<string, unknown>,
        notes: loaded?.notes ?? "",
        expected_hash: loaded?.ir_content_hash ?? undefined,
      });
      const savedId = String((saved as { ir_id?: string }).ir_id || irId);
      if (savedId !== irId) {
        setNotice(`${irId} has backtest runs, so this was saved as a new version, ${savedId}.`);
      }
      const detail = await fetchBacktestSpecDetail(savedId);
      applyDetail(detail as unknown as BacktestSpecSummary);
      if (savedId !== routeStrategyIrId) onNavigateStrategy?.(savedId);
      void queryClient.invalidateQueries({ queryKey: ["strategy-specs-library"] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }, [savedDoc, loaded, applyDetail, routeStrategyIrId, onNavigateStrategy, queryClient]);

  const startNew = () => {
    onNavigateStrategy?.(null);
    applyDetail(null);
  };

  const problems = diagnostics?.length ?? 0;
  const isLegacy = Boolean(loaded?.ir_id) && !doc;

  return (
    <div className="relative flex min-h-0 flex-1 flex-col overflow-y-auto bg-surface-raised">
      <div className="mx-auto w-full max-w-7xl space-y-3 px-3 py-4 sm:px-6">
        <Card className="flex flex-wrap items-center justify-between gap-3 px-3 py-2 shadow-none">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <Badge variant={dirty ? "warning" : "muted"} className="px-2 py-0.5 text-[11px]">
              {isLegacy ? "Legacy" : isNew ? "Draft" : dirty ? "Unsaved changes" : "Saved"}
            </Badge>
            {loaded?.ir_id ? <span className="truncate font-mono text-[10px] text-muted-foreground">{loaded.ir_id}</span> : null}
            {doc ? (
              <span className={problems ? "text-[11px] text-warn" : "text-[11px] text-ink-muted"}>
                {diagnostics == null ? "Checking…" : problems ? `${problems} problem${problems === 1 ? "" : "s"}` : "Valid version 3 document"}
              </span>
            ) : null}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Button type="button" variant="outline" size="sm" onClick={() => setLibraryOpen(true)}>
              Strategy library
            </Button>
            <Button type="button" variant="outline" size="sm" onClick={startNew}>
              New strategy
            </Button>
            {doc ? (
              <>
                {dirty && !isNew ? (
                  <Button type="button" variant="ghost" size="sm" onClick={() => void reload()}>
                    Revert
                  </Button>
                ) : null}
                <Button type="button" size="sm" onClick={() => void save()} disabled={saving || (!dirty && !isNew)}>
                  {saving ? "Saving…" : "Save"}
                </Button>
              </>
            ) : null}
          </div>
        </Card>

        {remoteChanged ? (
          <div role="status" className="flex flex-wrap items-center gap-2 rounded border border-accent/40 bg-accent-soft px-3 py-2 text-[12px] text-ink">
            This strategy was saved elsewhere (SigmaRail MCP or another tab).
            {dirty ? " Reloading discards your unsaved edits." : null}
            <Button type="button" size="sm" onClick={() => void reload()}>
              Reload
            </Button>
          </div>
        ) : null}
        {notice ? <div role="status" className="rounded border border-accent/30 bg-accent-soft px-3 py-2 text-[12px] text-ink">{notice}</div> : null}
        {error ? <div role="alert" className="rounded border border-danger/30 bg-danger-soft px-3 py-2 text-[12px] text-danger">{error}</div> : null}

        {isLegacy && loaded ? <StoredStrategyReadOnly spec={loaded} /> : null}

        {doc && authoringQuery.data ? (
          <V3StrategyEditor
            doc={doc}
            onChange={setDoc}
            authoring={authoringQuery.data}
            diagnostics={diagnostics ?? []}
            activeTab={activeTab}
            onTabChange={setActiveTab}
          />
        ) : null}
        {doc && authoringQuery.isError ? (
          <div role="alert" className="rounded border border-danger/30 bg-danger-soft px-3 py-2 text-[12px] text-danger">
            Could not load the version 3 authoring metadata: {String(authoringQuery.error)}
          </div>
        ) : null}
      </div>

      <SpecLibraryModal
        isOpen={libraryOpen}
        onClose={() => setLibraryOpen(false)}
        onSelectSpec={(spec) => {
          if (spec.catalog_template_id) {
            setError("Schema 2 templates can't be opened: write a new version 3 strategy instead (ADR 0025).");
            return;
          }
          if (spec.ir_id) onNavigateStrategy?.(spec.ir_id);
        }}
        onDuplicateSpec={(spec) => {
          void (async () => {
            setError(null);
            try {
              const detail = spec.ir_id ? await fetchBacktestSpecDetail(spec.ir_id) : null;
              if (!detail || detail.schema_status !== "v3" || !isV3Document(detail.spec)) {
                setError("Only version 3 strategies can be copied (ADR 0025).");
                return;
              }
              const newId = newStrategyIrId();
              const copy = { ...(detail.spec as V3Document), name: `Copy of ${(detail.spec as V3Document).name}` };
              await saveBacktestSpec({ ir_id: newId, title: copy.name, spec: copy as unknown as Record<string, unknown> });
              onNavigateStrategy?.(newId);
              void queryClient.invalidateQueries({ queryKey: ["strategy-specs-library"] });
            } catch (err) {
              setError(err instanceof Error ? err.message : "Copy failed");
            }
          })();
        }}
      />
    </div>
  );
}
