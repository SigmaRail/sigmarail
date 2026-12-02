import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Badge } from "@sb/webapp-core/components/ui/badge";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { ApiError, fetchBacktestSpecDetail, fetchBacktestSpecHead, saveBacktestSpec } from "../../api/backtests";
import { fetchV3Authoring, validateV3Document } from "../../api/strategyV3";
import type { BacktestSpecSummary, StrategyLastSaved } from "../../types";
import { SpecLibraryModal } from "../workbench/SpecLibraryModal";
import { StoredStrategyReadOnly } from "../workbench/StoredStrategyReadOnly";
import { V3ConflictPanel } from "./V3ConflictPanel";
import { V3UniverseResults } from "./V3UniverseResults";
import { V3StrategyEditor } from "./V3StrategyEditor";
import {
  blankV3Document,
  documentForEditing,
  documentForSave,
  isV3Document,
  type V3Diagnostic,
  type V3Document,
  type V3RuleDescriptions,
} from "./v3Document";
import type { V3ExprDescriptions } from "./V3ExprView";
import {
  canonical,
  describeItemKey,
  reconcileRemote,
  resolveConflicts,
  type V3MergeConflict,
  type V3Resolution,
} from "./v3Merge";

function newStrategyIrId(): string {
  return `strat-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
}

const TAB_KEYS = new Set(["universe", "alpha", "portfolio", "risk", "execution", "settings"]);

/** How often Studio checks for saves made elsewhere (design section 6.3). */
export const HEAD_POLL_MS = 5_000;

/** "SigmaRail MCP agent", or the person who saved. */
export function describeSaver(lastSaved: StrategyLastSaved | null | undefined): string {
  if (!lastSaved) return "another author";
  if (lastSaved.source === "mcp") return "SigmaRail MCP agent";
  const email = lastSaved.user?.email;
  if (email) return lastSaved.source === "studio" ? email : `${email} (${lastSaved.source})`;
  return lastSaved.source;
}

function formatTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? iso
    : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

/** The last document the server has, and the hash the next save must name (ADR 0026). */
type Base = { doc: V3Document; hash: string | null };

/** Conflicts still to resolve, and the local document **Keep mine** restores from. */
type Pending = { conflicts: V3MergeConflict[]; mine: V3Document };

type Detail = BacktestSpecSummary & { spec?: unknown };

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
 *
 * People and agents edit the same document (ADR 0026). Studio keeps `base`, the last saved
 * document, and `doc`, the local edits. Saves made elsewhere are merged into unsaved edits
 * item by item; edits to the same item are conflicts the author resolves before saving.
 * Saving needs only a valid outline; running needs zero problems (ADR 0027).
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
  const [base, setBase] = useState<Base | null>(null);
  const [doc, setDoc] = useState<V3Document | null>(null);
  const [diagnostics, setDiagnostics] = useState<V3Diagnostic[] | null>(null);
  const [ruleDescriptions, setRuleDescriptions] = useState<V3RuleDescriptions>({});
  const [expressionDescriptions, setExpressionDescriptions] = useState<V3ExprDescriptions>({});
  const [changed, setChanged] = useState<Set<string>>(() => new Set());
  const [pending, setPending] = useState<Pending | null>(null);
  const [libraryOpen, setLibraryOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [remoteNotice, setRemoteNotice] = useState<string | null>(null);

  // Async callbacks read the latest state through refs, never a stale closure.
  const baseRef = useRef(base);
  const docRef = useRef(doc);
  const pendingRef = useRef(pending);
  baseRef.current = base;
  docRef.current = doc;
  pendingRef.current = pending;

  const authoringQuery = useQuery({ queryKey: ["strategy-v3-authoring"], queryFn: fetchV3Authoring, staleTime: Infinity });

  const applyDetail = useCallback((detail: Detail | null) => {
    setLoaded(detail);
    setError(null);
    setChanged(new Set());
    setPending(null);
    setRemoteNotice(null);
    if (detail && detail.schema_status === "v3" && isV3Document(detail.spec)) {
      const editable = documentForEditing(detail.spec);
      setDoc(editable);
      setBase({ doc: documentForSave(editable), hash: detail.ir_content_hash ?? null });
    } else if (detail) {
      setDoc(null);
      setBase(null);
    } else {
      const fresh = blankV3Document("Untitled strategy");
      setDoc(fresh);
      setBase({ doc: documentForSave(fresh), hash: null });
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
        if (!cancelled) applyDetail(detail as unknown as Detail);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Could not load the strategy");
      });
    return () => {
      cancelled = true;
    };
  }, [routeStrategyIrId, initialSpec?.ir_id, applyDetail]);

  const savedDoc = useMemo(() => (doc ? documentForSave(doc) : null), [doc]);
  const isNew = !loaded?.ir_id;

  // Opening another saved strategy starts with every expression collapsed again (issue #152);
  // saving a new strategy, which gives it an id, keeps what the author has open.
  const [editorSession, setEditorSession] = useState(0);
  const shownId = useRef(loaded?.ir_id);
  useEffect(() => {
    const id = loaded?.ir_id;
    if (id && shownId.current && id !== shownId.current) setEditorSession((n) => n + 1);
    if (id) shownId.current = id;
  }, [loaded?.ir_id]);
  const dirty = Boolean(savedDoc && base && canonical(savedDoc) !== canonical(base.doc));

  // Validate as the author edits; diagnostics carry rule-id paths, plus rule descriptions.
  const validateSeq = useRef(0);
  useEffect(() => {
    if (!savedDoc) {
      setDiagnostics(null);
      setRuleDescriptions({});
      setExpressionDescriptions({});
      return;
    }
    const seq = ++validateSeq.current;
    const timer = window.setTimeout(() => {
      void validateV3Document(savedDoc)
        .then((result) => {
          if (seq !== validateSeq.current) return;
          setDiagnostics(result.diagnostics);
          setRuleDescriptions(result.rules ?? {});
          setExpressionDescriptions(result.expressions ?? {});
        })
        .catch((err: unknown) => {
          if (seq === validateSeq.current) setError(err instanceof Error ? err.message : "Validation failed");
        });
    }, 400);
    return () => window.clearTimeout(timer);
  }, [savedDoc]);

  /** Fetch the stored document and merge it into the local edits (design section 6.3). */
  const pulling = useRef(false);
  const pullRemote = useCallback(async () => {
    const irId = loaded?.ir_id;
    if (!irId || pulling.current) return;
    pulling.current = true;
    try {
      const detail = (await fetchBacktestSpecDetail(irId)) as unknown as Detail;
      const currentBase = baseRef.current;
      const currentDoc = docRef.current;
      if (!currentBase || !currentDoc || detail.schema_status !== "v3" || !isV3Document(detail.spec)) {
        applyDetail(detail);
        return;
      }
      const theirs = documentForSave(documentForEditing(detail.spec));
      const result = reconcileRemote(currentBase.doc, documentForSave(currentDoc), theirs);
      setLoaded(detail);
      setBase({ doc: theirs, hash: detail.ir_content_hash ?? null });
      setDoc(documentForEditing(result.doc));
      setChanged((prev) => new Set([...prev, ...result.changed]));
      const earlier = pendingRef.current;
      const kept = earlier?.conflicts.filter((c) => !result.conflicts.some((n) => n.key === c.key)) ?? [];
      const conflicts = [...kept, ...result.conflicts];
      setPending(conflicts.length ? { conflicts, mine: earlier?.mine ?? result.mine } : null);
      const what = [...result.changed].map(describeItemKey).join(", ");
      setRemoteNotice(
        `Updated by ${describeSaver(detail.last_saved)} at ${formatTime(detail.last_saved?.at ?? detail.updated_at)}` +
          (what ? `. Changed: ${what}.` : "."),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the latest version");
    } finally {
      pulling.current = false;
    }
  }, [loaded?.ir_id, applyDetail]);

  const headQuery = useQuery({
    queryKey: ["strategy-head", loaded?.ir_id],
    queryFn: () => fetchBacktestSpecHead(loaded!.ir_id!),
    enabled: Boolean(loaded?.ir_id && base),
    refetchInterval: HEAD_POLL_MS,
  });
  const remoteHash = headQuery.data?.ir_content_hash ?? null;
  useEffect(() => {
    if (saving || !remoteHash || !base?.hash || remoteHash === base.hash) return;
    void pullRemote();
  }, [remoteHash, base?.hash, saving, pullRemote]);

  const revert = useCallback(() => {
    if (!base) return;
    setDoc(documentForEditing(base.doc));
    setPending(null);
    setError(null);
  }, [base]);

  const resolve = useCallback((conflict: V3MergeConflict, choice: V3Resolution) => {
    const current = pendingRef.current;
    const currentDoc = docRef.current;
    if (!current || !currentDoc) return;
    if (choice === "mine") {
      const next = resolveConflicts({ document: documentForSave(currentDoc), conflicts: [conflict] }, current.mine, {
        [conflict.key]: "mine",
      });
      setDoc(documentForEditing(next));
    }
    const rest = current.conflicts.filter((c) => c.key !== conflict.key);
    setPending(rest.length ? { ...current, conflicts: rest } : null);
  }, []);

  const save = useCallback(async () => {
    if (!savedDoc || pendingRef.current) return;
    setSaving(true);
    setError(null);
    try {
      const irId = loaded?.ir_id || newStrategyIrId();
      const saved = await saveBacktestSpec({
        ir_id: irId,
        title: savedDoc.name.trim() || irId,
        spec: savedDoc as unknown as Record<string, unknown>,
        notes: loaded?.notes ?? "",
        expected_hash: loaded?.ir_id ? (baseRef.current?.hash ?? undefined) : undefined,
      });
      const savedId = saved.ir_id || irId;
      setLoaded({ ...saved, ir_id: savedId });
      setBase({ doc: savedDoc, hash: saved.ir_content_hash ?? null });
      setChanged(new Set());
      setRemoteNotice(null);
      if (savedId !== routeStrategyIrId) onNavigateStrategy?.(savedId);
      void queryClient.invalidateQueries({ queryKey: ["strategy-specs-library"] });
    } catch (err) {
      if (err instanceof ApiError && err.code === "conflict" && loaded?.ir_id) {
        await pullRemote();
        setError("Someone else saved first. Their changes are merged in below; review them and save again.");
      } else {
        setError(err instanceof Error ? err.message : "Save failed");
      }
    } finally {
      setSaving(false);
    }
  }, [savedDoc, loaded, routeStrategyIrId, onNavigateStrategy, queryClient, pullRemote]);

  const startNew = () => {
    onNavigateStrategy?.(null);
    applyDetail(null);
  };

  const problems = diagnostics?.length ?? 0;
  const isLegacy = Boolean(loaded?.ir_id) && !doc;
  const conflictCount = pending?.conflicts.length ?? 0;
  const lastSaved = loaded?.last_saved;
  let status: string | null = null;
  if (doc) {
    const count = `${problems} problem${problems === 1 ? "" : "s"}`;
    if (diagnostics == null) status = "Checking…";
    else if (isNew || dirty) status = problems ? `Not runnable: ${count}` : "Runnable";
    else status = problems ? `Saved · not runnable: ${count}` : "Saved · runnable";
  }

  return (
    <div className="relative flex min-h-0 flex-1 flex-col overflow-y-auto bg-surface-raised">
      <div className="mx-auto w-full max-w-7xl space-y-3 px-3 py-4 sm:px-6">
        <Card className="flex flex-wrap items-center justify-between gap-3 px-3 py-2 shadow-none">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <Badge variant={dirty || conflictCount ? "warning" : "muted"} className="px-2 py-0.5 text-[11px]">
              {isLegacy ? "Legacy" : isNew ? "Draft" : conflictCount ? "Conflicts" : dirty ? "Unsaved changes" : "Saved"}
            </Badge>
            {loaded?.ir_id ? <span className="truncate font-mono text-[10px] text-muted-foreground">{loaded.ir_id}</span> : null}
            {status ? (
              <span data-testid="strategy-status" className={problems ? "text-[11px] text-warn" : "text-[11px] text-ink-muted"}>
                {status}
              </span>
            ) : null}
            {lastSaved && doc ? (
              <span data-testid="last-saved" className="text-[10px] text-ink-muted">
                Last saved by {describeSaver(lastSaved)} at {formatTime(lastSaved.at)}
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
                {(dirty || conflictCount > 0) && !isNew ? (
                  <Button type="button" variant="ghost" size="sm" onClick={revert}>
                    Revert
                  </Button>
                ) : null}
                <Button
                  type="button"
                  size="sm"
                  onClick={() => void save()}
                  disabled={saving || conflictCount > 0 || (!dirty && !isNew)}
                  title={conflictCount ? "Resolve every conflict before saving" : undefined}
                >
                  {saving ? "Saving…" : "Save"}
                </Button>
              </>
            ) : null}
          </div>
        </Card>

        {remoteNotice ? (
          <div
            role="status"
            data-testid="remote-notice"
            className="rounded border border-accent/40 bg-accent-soft px-3 py-2 text-[12px] text-ink"
          >
            {remoteNotice}
          </div>
        ) : null}
        {pending ? <V3ConflictPanel conflicts={pending.conflicts} onResolve={resolve} /> : null}
        {error ? (
          <div role="alert" className="rounded border border-danger/30 bg-danger-soft px-3 py-2 text-[12px] text-danger">
            {error}
          </div>
        ) : null}

        {isLegacy && loaded ? <StoredStrategyReadOnly spec={loaded} /> : null}

        {doc && authoringQuery.data ? (
          <V3StrategyEditor
            key={editorSession}
            doc={doc}
            onChange={setDoc}
            authoring={authoringQuery.data}
            diagnostics={diagnostics ?? []}
            activeTab={activeTab}
            onTabChange={setActiveTab}
            ruleDescriptions={ruleDescriptions}
            expressionDescriptions={expressionDescriptions}
            highlighted={changed}
            universeResults={<V3UniverseResults doc={doc} />}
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
