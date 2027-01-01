import { formatDateTime } from "../../lib/format";
import { IdBadge } from "../IdBadge";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type MutableRefObject } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { useGenerateLocalePath } from "@sb/webapp-core/hooks";
import { Badge } from "@sb/webapp-core/components/ui/badge";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@sb/webapp-core/components/ui/dropdown-menu";
import { MoreHorizontal, X } from "lucide-react";
import { backtestRunPath, strategyRevision } from "../../routes";
import {
  ApiError,
  fetchBacktestJob,
  fetchBacktestRuns,
  fetchBacktestSpecDetail,
  fetchBacktestSpecHead,
  saveBacktestSpec,
  submitBacktest,
} from "../../api/backtests";
import { firstProblemTab, lastRunSettings, type LastRunSettings } from "../../lib/strategyRun";
import { ConditionPeriodProvider } from "./V3ConditionCharts";
import { readLastStrategy, writeLastStrategy } from "../../lib/lastStrategy";
import { validateV3Document, type V3ValidationResult } from "../../api/strategyV3";
import { useAuthoringQuery } from "../../lib/useAuthoring";
import type { BacktestSpecSummary, ScreenHandoff, StrategyLastSaved } from "../../types";
import { errorText, useSlowPending } from "../RequestState";
import { PanelState } from "../PanelState";
import { SpecLibraryModal } from "../workbench/SpecLibraryModal";
import { StoredStrategyReadOnly } from "../workbench/StoredStrategyReadOnly";
import { BacktestRunSetupDialog } from "../BacktestRunSetupDialog";
import { V3ConflictPanel } from "./V3ConflictPanel";
import { Learnable } from "../../learn/Learnable";
import { StageBar } from "../StageBar";
import { TryAgainButton } from "../TryAgainButton";
import { VersionRecords } from "../VersionRecords";
import { V3NameInput } from "./V3NameInput";
import { RESULTS_VIEW_PARAM, resultsViewOf, type ResultsView } from "../workbench/ScreenCards";
import { focusHome } from "./focusReturn";
import { isLookBack, type QueryCheck } from "./LookBackProblems";
import { V3UniverseResults } from "./V3UniverseResults";
import { resultsKey } from "./V3UniverseFunnel";
import { V3StrategyEditor } from "./V3StrategyEditor";
import { useUnsavedDraftQuestion } from "./useUnsavedDraftQuestion";
import { problemCount,
  blankV3Document,
  diagnosticsUnder,
  documentForEditing,
  documentForSave,
  isV3Document,
  type V3Diagnostic,
  type V3Document,
  type V3Query,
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
import { rowFieldTitles } from "./plainFieldNames";
import { draftFromScreen, startsWithDollarVolume } from "./startingRule";
import { newStrategyIrId } from "./strategyCopy";
import {
  clearDraft,
  clearNewDraft,
  clearOwnDraft,
  draftKey,
  ownsNewDraft,
  parseDraft,
  readDraft,
  TAB_ID,
  writeDraft,
  type KeptDraft,
  type V3Draft,
} from "./v3Draft";
import { describeTabChanges, mergeOtherTab, otherTabEdits } from "./v3Tabs";
import { markUpdating, currentDescriptions, currentDiagnostics } from "./v3Descriptions";

/** What a draft holds, whichever tab wrote it and when. */
function draftContent(draft: V3Draft): string {
  return canonical({ doc: draft.doc, base: draft.base, baseHash: draft.baseHash });
}

const LOADED_NOTICE = "Loaded the other tab's edits";
const LOADED_INTO_YOURS = `${LOADED_NOTICE} into yours.`;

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

/** How long the editor waits after the last edit before keeping the draft in the browser. */
export const DRAFT_WRITE_MS = 500;

/** Whether a stored draft holds anything the freshly loaded document does not. */
function draftDiffers(draft: V3Draft, loadedDoc: V3Document): boolean {
  return canonical(draft.doc) !== canonical(loadedDoc);
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return "";
  // One date form everywhere (#1003): "10 Dec 2026, 23:26".
  return formatDateTime(iso);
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
  /** A saved strategy whose document starts a new, unsaved draft (Start from the worked example, #715 C1). */
  draftFrom?: string | null;
  /** Update the address bar when opening or saving a strategy; `null` starts a new draft. */
  onNavigateStrategy?: (irId: string | null, options?: { replace?: boolean }) => void;
  /**
   * "New strategy": open "How do you want to begin?" (#431). It is given this page's never-saved
   * draft when the browser couldn't store it, so the draft still waits there.
   */
  onNewStrategy?: (unstored: KeptDraft | null) => void;
  /** The editor left the page while it had a never-saved draft the browser couldn't store. */
  onLeaveWithUnstoredDraft?: (unstored: KeptDraft) => void;
  /** Changes with each press of the worked example's button, so a second press starts a fresh copy. */
  exampleStart?: number | null;
  /**
   * The never-saved draft the person agreed to discard for the worked example, as `canonical` text
   * (#1359). The draft goes, and the answer is used up, only when the example has arrived; a draft
   * edited since is asked about again.
   */
  discardForExample?: MutableRefObject<string | null>;
  /** The never-saved draft the person agreed to discard for `screenHandoff`, as `canonical` text (#1366). */
  discardForScreen?: MutableRefObject<string | null>;
  /** The kept draft a new strategy opens with, instead of offering it (#1359). */
  draftToOpen?: MutableRefObject<KeptDraft | null>;
  /** A screen sent from Screens → Use in strategy (issue #429). */
  screenHandoff?: ScreenHandoff | null;
  /** The handoff was used, refused or declined; don't send it again. */
  onScreenHandoffDone?: () => void;
};

/**
 * A converted screen waiting to become a draft. Two questions can hold it: `ask`, a saved strategy
 * has unsaved edits; `askDraft`, a never-saved draft would be replaced (#1359). The answers are
 * `replace` (into the open strategy), `new`, `useDraft` (into the never-saved draft) and
 * `discardDraft`.
 */
type PendingScreen = {
  name: string;
  query: V3Query;
  mode: "auto" | "ask" | "askDraft" | "new" | "replace" | "useDraft" | "discardDraft";
  /** The draft the question named, as `canonical` text: `discardDraft` removes only that one (#1366). */
  named?: string | null;
};

/** The never-saved edits in the editor on the page now, for a save whose own editor was left before the answer (#1373). */
const editorOnPage: { unsavedNew: (() => V3Document | null) | null } = { unsavedNew: null };

const HANDOFF_MODE = { use: "useDraft", discard: "discardDraft" } as const;

/**
 * Studio's strategy page (ADR 0025): version 3 documents are edited slot by slot; every
 * other saved strategy is shown read-only as legacy history.
 *
 * People and agents edit the same document (ADR 0026). Studio keeps `base`, the last saved
 * document, and `doc`, the local edits. Saves made elsewhere are merged into unsaved edits
 * item by item; edits to the same item are conflicts the author resolves before saving.
 * Saving needs only a valid outline; running needs zero problems (ADR 0027).
 */
export function V3StrategyPanel({
  initialSpec,
  routeStrategyIrId,
  draftFrom,
  onNavigateStrategy,
  onNewStrategy,
  onLeaveWithUnstoredDraft,
  exampleStart,
  discardForExample,
  discardForScreen,
  draftToOpen,
  screenHandoff,
  onScreenHandoffDone,
}: V3StrategyPanelProps) {
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const tabParam = searchParams.get("slot") ?? "universe";
  const activeTab = TAB_KEYS.has(tabParam) ? tabParam : "universe";
  const location = useLocation();
  const setActiveTab = useCallback(
    (tab: string) => {
      // From the address as it is now: a navigation still in flight (Strategies' own
      // "?new=blank" for a screen from Screens) has changed the browser's address but not yet
      // this render's, and building on the older one would drop it (#1142, #998 item 1).
      const live = window.location.pathname === location.pathname ? window.location.search : null;
      const next = new URLSearchParams(live ?? searchParams);
      next.set("slot", tab);
      setSearchParams(next, { replace: true });
    },
    [searchParams, setSearchParams, location.pathname],
  );
  // Universe results as a list or the Screener's chart grid, kept in the address so a reload and
  // a move between slot tabs keep it (#1197). Not `view`: the app strips that Screener key from other pages.
  const resultsView = resultsViewOf(searchParams.get(RESULTS_VIEW_PARAM));
  const setResultsView = useCallback(
    (view: ResultsView) => {
      const live = window.location.pathname === location.pathname ? window.location.search : null;
      const next = new URLSearchParams(live ?? searchParams);
      if (view === "grid") next.set(RESULTS_VIEW_PARAM, "grid");
      else next.delete(RESULTS_VIEW_PARAM);
      setSearchParams(next, { replace: true });
    },
    [searchParams, setSearchParams, location.pathname],
  );

  const [loaded, setLoaded] = useState<BacktestSpecSummary | null>(initialSpec ?? null);
  const [base, setBase] = useState<Base | null>(null);
  const [doc, setDoc] = useState<V3Document | null>(null);
  const [diagnostics, setDiagnostics] = useState<V3Diagnostic[] | null>(null);
  const [ruleDescriptions, setRuleDescriptions] = useState<V3RuleDescriptions>({});
  const [expressionDescriptions, setExpressionDescriptions] = useState<V3ExprDescriptions>({});
  /** The document the descriptions above were made for (issue #513). */
  const [describedDoc, setDescribedDoc] = useState<V3Document | null>(null);
  const [changed, setChanged] = useState<Set<string>>(() => new Set());
  const [pending, setPending] = useState<Pending | null>(null);
  const [libraryOpen, setLibraryOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [remoteNotice, setRemoteNotice] = useState<string | null>(null);
  /** The strategy being fetched from the address bar, and why that fetch failed. */
  const [loadingId, setLoadingId] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [loadAttempt, setLoadAttempt] = useState(0);
  /** Why the last check failed; the check is retried by bumping `validateAttempt`. */
  const [validateError, setValidateError] = useState<unknown>(null);
  const [validateAttempt, setValidateAttempt] = useState(0);
  const [validating, setValidating] = useState(false);
  /** A draft kept from an earlier visit, offered back until the author restores or discards it. */
  const [draftOffer, setDraftOffer] = useState<V3Draft | null>(null);
  /** Edits to this strategy made in another tab, offered until the author loads or declines them (#476). */
  const [otherTab, setOtherTab] = useState<V3Draft | null>(null);
  /** The strategy another tab keeps in the browser's one place, so these never-saved edits aren't kept (#1366). */
  const [keptElsewhere, setKeptElsewhere] = useState<string | null>(null);
  /** The never-saved draft this tab restored, as `canonical` text: its own to replace while it is still stored so. */
  const restoredNew = useRef<string | null>(null);
  /** Counts what cancels a draft write that is still wanted: the other tab clearing the stored draft (#533), a failed save. */
  const [storedCleared, setStoredCleared] = useState(0);
  /** The stored draft this tab took as its own instead of writing the same edits again (#533). */
  const adoptedDraft = useRef<string | null>(null);
  /** The Run backtest dialog for this saved strategy (#506, #436). */
  // The New backtest form also opens from the address (?backtest=new), so a tour step can show it (#918).
  const [runOpenState, setRunOpenState] = useState(false);
  const runFromAddress = searchParams.get("backtest") === "new";
  const runOpen = runOpenState || runFromAddress;
  const setRunOpen = useCallback(
    (open: boolean) => {
      setRunOpenState(open);
      if (!open && runFromAddress) {
        const next = new URLSearchParams(searchParams);
        next.delete("backtest");
        setSearchParams(next, { replace: true });
      }
    },
    [runFromAddress, searchParams, setSearchParams],
  );
  /** The run this page last queued, linked from the notice (#436). */
  const [queuedRunId, setQueuedRunId] = useState<string | null>(null);
  const generateLocalePath = useGenerateLocalePath();

  // Async callbacks read the latest state through refs, never a stale closure.
  const baseRef = useRef(base);
  const docRef = useRef(doc);
  const pendingRef = useRef(pending);
  baseRef.current = base;
  docRef.current = doc;
  pendingRef.current = pending;

  const authoringQuery = useAuthoringQuery();

  /** The draft write waiting out its debounce; flushed on unmount and page hide, dropped on save. */
  const pendingDraft = useRef<{ id: string | null; draft: V3Draft; timer: number } | null>(null);
  const cancelDraftWrite = useCallback(() => {
    if (pendingDraft.current) window.clearTimeout(pendingDraft.current.timer);
    pendingDraft.current = null;
  }, []);
  const flushDraftWrite = useCallback(() => {
    const pendingWrite = pendingDraft.current;
    if (!pendingWrite) return;
    window.clearTimeout(pendingWrite.timer);
    if (!pendingWrite.id) {
      if (!ownsNewDraft(restoredNew.current)) {
        // Held, not written over the other tab's, until its place is free (#1366). The draft restored
        // here has gone on there, and stays that tab's even if it is changed back.
        restoredNew.current = null;
        pendingDraft.current = { ...pendingWrite, timer: 0 };
        setKeptElsewhere(readDraft(null)?.doc.name.trim() || "Untitled strategy");
        return;
      }
      setKeptElsewhere(null);
    }
    pendingDraft.current = null;
    writeDraft(pendingWrite.id, pendingWrite.draft);
  }, []);
  useEffect(() => {
    window.addEventListener("pagehide", flushDraftWrite);
    return () => {
      window.removeEventListener("pagehide", flushDraftWrite);
      flushDraftWrite();
    };
  }, [flushDraftWrite]);

  const { askAboutDraft, dropDraftQuestion, draftQuestion } = useUnsavedDraftQuestion();
  const ownDiscardForExample = useRef<string | null>(null);
  const discardAnswer = discardForExample ?? ownDiscardForExample;
  const ownDraftToOpen = useRef<KeptDraft | null>(null);
  const opensWith = draftToOpen ?? ownDraftToOpen;
  const navigateStrategyRef = useRef(onNavigateStrategy);
  navigateStrategyRef.current = onNavigateStrategy;
  // The address drops the press's number when a slot tab is chosen; that isn't another press.
  const [lastExampleStart, setLastExampleStart] = useState(exampleStart ?? null);
  if (exampleStart != null && exampleStart !== lastExampleStart) setLastExampleStart(exampleStart);

  /** This page's never-saved edits, in case the browser couldn't store them. */
  const unsavedNewRef = useRef<V3Document | null>(null);
  const unsavedNewAt = useRef<string | null>(null);
  /** Whether the author is looking at never-saved edits, so keeping the draft changes nothing. */
  const draftOnScreen = useRef(false);
  /**
   * The never-saved draft a new strategy would replace: this page's edits where the browser doesn't
   * keep them, or the stored one, whichever tab wrote it.
   */
  const neverSavedDraft = useCallback((): KeptDraft | null => {
    const stored = readDraft(null);
    const mine = unsavedNewRef.current;
    const notStored = mine && (!stored || canonical(stored.doc) !== canonical(mine));
    return notStored ? { doc: mine, savedAt: null } : stored;
  }, []);

  // Leaving the page (Back, Forward, another tab of Strategies) hands up a draft the browser couldn't
  // store. Declared after the draft write's flush, so it reads what that write stored.
  const leaveWithUnstored = useRef(onLeaveWithUnstoredDraft);
  leaveWithUnstored.current = onLeaveWithUnstoredDraft;
  const left = useRef(false);
  /** This page's never-saved edits when what is stored isn't them: nothing, or another tab's draft. */
  const unstoredNew = useCallback((): KeptDraft | null => {
    const mine = unsavedNewRef.current;
    const stored = readDraft(null);
    if (!mine || (stored && canonical(stored.doc) === canonical(mine))) return null;
    return { doc: mine, savedAt: unsavedNewAt.current };
  }, []);
  useEffect(() => {
    left.current = false;
    const mine = () => unsavedNewRef.current;
    editorOnPage.unsavedNew = mine;
    return () => {
      left.current = true;
      if (editorOnPage.unsavedNew === mine) editorOnPage.unsavedNew = null;
      const unstored = unstoredNew();
      if (!unstored) return;
      // Only once the editor is really gone: in development React runs this once with it still there.
      queueMicrotask(() => {
        if (left.current) leaveWithUnstored.current?.(unstored);
      });
    };
  }, [unstoredNew]);

  // Opening another saved strategy starts with every expression collapsed again (issue #152);
  // saving a new strategy, which gives it an id, keeps what the author has open.
  const [editorSession, setEditorSession] = useState(0);
  const [saves, setSaves] = useState(0);
  const nameInputRef = useRef<HTMLInputElement>(null);
  const slotTabsRef = useRef<HTMLDivElement>(null);
  /** Closing the notice hides that message only; the tab on show takes the focus its button had (#1402). */
  const closeNotice = () => {
    setRemoteNotice(null);
    const tab = slotTabsRef.current?.querySelector<HTMLElement>('[role="tab"][data-state="active"]');
    (tab ?? nameInputRef.current)?.focus();
  };
  /** Counts the times the name should take focus, because the button that asked is gone (#1359). */
  const [nameFocus, setNameFocus] = useState(0);
  useEffect(() => {
    if (nameFocus) nameInputRef.current?.focus();
  }, [nameFocus]);
  /** The copy just made in the library, until it is open and its name has the focus (#1402). */
  const openedCopy = useRef<string | null>(null);

  /** Counts the documents opened here, so a save that finishes later can tell whether its own is still open. */
  const opened = useRef(0);
  /** The strategy this page has just saved from the editor: its address opens nothing (#1373). */
  const savedHere = useRef<string | null>(null);

  const applyDetail = useCallback((detail: Detail | null) => {
    opened.current += 1;
    restoredNew.current = null;
    setLoaded(detail);
    setError(null);
    setChanged(new Set());
    setPending(null);
    setRemoteNotice(null);
    setLoadError(null);
    if (detail && detail.schema_status === "v3" && isV3Document(detail.spec)) {
      const editable = documentForEditing(detail.spec);
      const saved = documentForSave(editable);
      setDoc(editable);
      setBase({ doc: saved, hash: detail.ir_content_hash ?? null });
      const draft = readDraft(detail.ir_id);
      setDraftOffer(draft && draftDiffers(draft, saved) ? draft : null);
    } else if (detail) {
      setDoc(null);
      setBase(null);
      setDraftOffer(null);
    } else {
      const fresh = blankV3Document("Untitled strategy");
      const saved = documentForSave(fresh);
      setDoc(fresh);
      setBase({ doc: saved, hash: null });
      const draft = readDraft(null);
      setDraftOffer(draft && draftDiffers(draft, saved) ? draft : null);
    }
  }, []);

  /** Opens the never-saved draft in the editor: the same as restoring it, without the offer. */
  const openKeptDraft = useCallback(
    (kept: KeptDraft) => {
      applyDetail(null);
      restoredNew.current = canonical(kept.doc);
      setDoc(documentForEditing(kept.doc));
      setDraftOffer(null);
      if (kept.savedAt) setRemoteNotice(`Restored your unsaved changes from ${formatTime(kept.savedAt)}.`);
      setEditorSession((n) => n + 1);
      if (kept.focusName) setNameFocus((n) => n + 1);
    },
    [applyDetail],
  );

  // Load from the address bar, or start a new version 3 draft: blank, or from a saved strategy's document.
  useEffect(() => {
    const id = (routeStrategyIrId || initialSpec?.ir_id || "").trim();
    dropDraftQuestion();
    // The first save gave the strategy open here its address. Loading it would put the saved version
    // over what was typed during the save (#1373).
    if (id && id === savedHere.current) {
      setLoadingId(null);
      setLoadError(null);
      return;
    }
    savedHere.current = null;
    // Leaving a strategy keeps its last edits. Loading the same one again doesn't write them: they
    // may be held back from another tab's (issue #476).
    if (!id || pendingDraft.current?.id !== id) flushDraftWrite();
    // A new strategy the browser doesn't keep goes along to the page, as when the editor leaves it (#1366).
    const unstored = id ? unstoredNew() : null;
    if (unstored) leaveWithUnstored.current?.(unstored);
    if (!id && draftFrom) {
      // A direct link, a reload and Back come here without a button having asked (#1359).
      const draft = neverSavedDraft();
      if (draft && canonical(draft.doc) !== discardAnswer.current) {
        setLoadingId(null);
        askAboutDraft({
          question: { from: "example", draftName: draft.doc.name },
          onKeep: () => {
            // Edits still on the page stay as they are; otherwise the draft is read back.
            const shown = draftOnScreen.current ? unsavedNewRef.current : null;
            const kept = shown ? { doc: shown, savedAt: null } : (neverSavedDraft() ?? draft);
            opensWith.current = { ...kept, focusName: true };
            // Replaces the example's address, so Back doesn't return to the question.
            navigateStrategyRef.current?.(null, { replace: true });
          },
          onDiscard: () => {
            discardAnswer.current = canonical(draft.doc);
            setLoadAttempt((n) => n + 1);
          },
        });
        return;
      }
      let cancelled = false;
      setLoadingId(draftFrom);
      setLoadError(null);
      void fetchBacktestSpecDetail(draftFrom)
        .then((detail) => {
          if (cancelled) return;
          const spec = (detail as unknown as Detail).spec;
          if (!isV3Document(spec)) throw new Error("The worked example isn't a version 3 strategy");
          if (discardAnswer.current !== null) {
            const now = neverSavedDraft();
            const agreed = discardAnswer.current;
            const asAgreed = !now || canonical(now.doc) === agreed;
            discardAnswer.current = null;
            if (!asAgreed) {
              setLoadAttempt((n) => n + 1);
              return;
            }
            clearNewDraft(restoredNew.current, agreed);
          }
          applyDetail(null);
          // Unsaved until Save, which gives it its own id; the example itself is never changed.
          // "Copy of …" so it can't be taken for the saved example the tour walks (#688 review).
          const copy = documentForEditing({ ...spec, name: `Copy of ${spec.name}` });
          setDoc(copy);
          // Untouched, it has no unsaved edits: no draft is kept, so New blank strategy offers none.
          setBase({ doc: documentForSave(copy), hash: null });
          setDraftOffer(null);
        })
        .catch((err: unknown) => {
          if (!cancelled) setLoadError(err ?? new Error("Could not load the worked example"));
        })
        .finally(() => {
          if (!cancelled) setLoadingId(null);
        });
      return () => {
        cancelled = true;
      };
    }
    if (!id) {
      setLoadingId(null);
      if (opensWith.current) openKeptDraft(opensWith.current);
      else applyDetail(null);
      return;
    }
    let cancelled = false;
    setLoadingId(id);
    setLoadError(null);
    void fetchBacktestSpecDetail(id)
      .then((detail) => {
        if (!cancelled) applyDetail(detail as unknown as Detail);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setLoadError(err ?? new Error("Could not load the strategy"));
        // A strategy that no longer opens isn't reopened next time.
        if (readLastStrategy() === id) writeLastStrategy(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingId(null);
      });
    return () => {
      cancelled = true;
    };
  }, [
    routeStrategyIrId,
    initialSpec?.ir_id,
    draftFrom,
    lastExampleStart,
    applyDetail,
    loadAttempt,
    flushDraftWrite,
    neverSavedDraft,
    unstoredNew,
    askAboutDraft,
    dropDraftQuestion,
    discardAnswer,
    opensWith,
    openKeptDraft,
  ]);

  // Strategies reopens the strategy last opened here (#715 C1).
  useEffect(() => {
    if (loaded?.ir_id) writeLastStrategy(loaded.ir_id);
  }, [loaded?.ir_id]);

  const savedDoc = useMemo(() => (doc ? documentForSave(doc) : null), [doc]);
  const isNew = !loaded?.ir_id;

  const shownId = useRef(loaded?.ir_id);
  useEffect(() => {
    const id = loaded?.ir_id;
    if (id && shownId.current && id !== shownId.current) setEditorSession((n) => n + 1);
    if (id) shownId.current = id;
  }, [loaded?.ir_id]);
  const dirty = Boolean(savedDoc && base && canonical(savedDoc) !== canonical(base.doc));
  unsavedNewRef.current = isNew && dirty ? savedDoc : null;
  // When those edits last changed: the time a draft the browser couldn't store is shown with (#431).
  const unsavedNewText = isNew && dirty && savedDoc ? canonical(savedDoc) : null;
  useEffect(() => {
    unsavedNewAt.current = unsavedNewText ? new Date().toISOString() : null;
  }, [unsavedNewText]);
  // Only descriptions of items unchanged since the check that made them (issue #513).
  const shownRuleDescriptions = useMemo(
    () => currentDescriptions(ruleDescriptions, describedDoc, savedDoc, validating ? markUpdating : undefined),
    [ruleDescriptions, describedDoc, savedDoc, validating],
  );
  // A check that failed found nothing out, and an earlier check's problems may be fixed since: none
  // are shown or counted until a check succeeds (#1401).
  const foundProblems = validateError ? null : diagnostics;
  const shownDiagnostics = useMemo(
    () => currentDiagnostics(foundProblems ?? [], describedDoc, savedDoc),
    [foundProblems, describedDoc, savedDoc],
  );
  const shownExpressionDescriptions = useMemo(
    () => currentDescriptions(expressionDescriptions, describedDoc, savedDoc),
    [expressionDescriptions, describedDoc, savedDoc],
  );

  // Validate as the author edits; diagnostics carry rule-id paths, plus rule descriptions.
  const validateSeq = useRef(0);
  // Recent check results by document, so returning to a checked document (Revert above all)
  // shows its own problems at once instead of the last edit's until the next check (#852).
  const checked = useRef(new Map<string, V3ValidationResult>());
  // A retry asks the server again rather than reusing a remembered result.
  const checkedAttempt = useRef(0);
  // The saved document's check is kept apart, so many edits can't push it out before a Revert
  // (#852 designer review).
  const savedKey = base ? canonical(base.doc) : null;
  const savedKeyRef = useRef(savedKey);
  savedKeyRef.current = savedKey;
  const savedCheck = useRef<{ key: string; result: V3ValidationResult } | null>(null);
  const applyCheck = useCallback((checkedDoc: V3Document, result: V3ValidationResult) => {
    setValidateError(null);
    setDiagnostics(result.diagnostics);
    setRuleDescriptions(result.rules ?? {});
    setExpressionDescriptions(result.expressions ?? {});
    setDescribedDoc(checkedDoc);
  }, []);
  // A layout effect, so a remembered check is applied before the browser paints: otherwise one
  // frame of "Checking…" shows between Revert and the saved document's own result (#852 review).
  useLayoutEffect(() => {
    if (!savedDoc) {
      setDiagnostics(null);
      setRuleDescriptions({});
      setExpressionDescriptions({});
      setValidateError(null);
      setValidating(false);
      return;
    }
    const seq = ++validateSeq.current;
    const key = canonical(savedDoc);
    const known = savedCheck.current?.key === key ? savedCheck.current.result : checked.current.get(key);
    if (known && validateAttempt === checkedAttempt.current) {
      applyCheck(savedDoc, known);
      setValidating(false);
      return;
    }
    checkedAttempt.current = validateAttempt;
    setValidating(true);
    const timer = window.setTimeout(() => {
      void validateV3Document(savedDoc)
        .then((result) => {
          checked.current.delete(key);
          checked.current.set(key, result);
          if (key === savedKeyRef.current) savedCheck.current = { key, result };
          // A few recent documents are enough: the saved one and the last edits.
          if (checked.current.size > 8) checked.current.delete(checked.current.keys().next().value!);
          if (seq !== validateSeq.current) return;
          applyCheck(savedDoc, result);
        })
        .catch((err: unknown) => {
          if (seq === validateSeq.current) setValidateError(err ?? new Error("Check failed"));
        })
        .finally(() => {
          if (seq === validateSeq.current) setValidating(false);
        });
    }, 400);
    return () => window.clearTimeout(timer);
  }, [savedDoc, validateAttempt, applyCheck]);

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
      const what = [...result.changed].map((key) => describeItemKey(key, authoringQuery.data?.allocation.fields)).join(", ");
      setRemoteNotice(
        `Updated by ${describeSaver(detail.last_saved)} on ${formatTime(detail.last_saved?.at ?? detail.updated_at)}` +
          (what ? `. Changed: ${what}.` : "."),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the latest version");
    } finally {
      pulling.current = false;
    }
  }, [loaded?.ir_id, applyDetail, authoringQuery.data]);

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

  // Revert discards every unsaved edit in one click, so it can be undone until the next edit or
  // save (#871).
  const [beforeRevert, setBeforeRevert] = useState<typeof doc>(null);
  useEffect(() => setBeforeRevert(null), [base]);
  const revert = useCallback(() => {
    if (!base) return;
    if (!pendingRef.current) setBeforeRevert(docRef.current);
    setDoc(documentForEditing(base.doc));
    setPending(null);
    setError(null);
    // What was loaded or merged in is gone with the edits (issue #513).
    setChanged(new Set());
    setRemoteNotice(null);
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
    // A new strategy's kept draft is brought up to what is being saved, so the answer can tell it from
    // another one. A saved strategy's edits may be held back from another tab's (issue #476).
    if (loaded?.ir_id) cancelDraftWrite();
    else flushDraftWrite();
    setDraftOffer(null);
    setSaving(true);
    setError(null);
    const openedBefore = opened.current;
    /** Whether the editor still shows what is being saved: an answer that comes later changes nothing in it (#1373). */
    const stillOpen = () => !left.current && opened.current === openedBefore;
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
      clearDraft(savedId);
      if (!loaded?.ir_id) {
        // An edit made while saving isn't a never-saved draft: it is kept under the strategy just saved.
        // The open editor does that itself; one left before the save finished has it done here.
        const mine = opened.current === openedBefore ? unsavedNewRef.current : null;
        const later = left.current && mine && canonical(mine) !== canonical(savedDoc) ? mine : null;
        if (later) {
          const savedAt = unsavedNewAt.current ?? new Date().toISOString();
          writeDraft(savedId, { doc: later, base: savedDoc, baseHash: saved.ir_content_hash ?? null, savedAt });
        }
        // What is stored may be another new strategy begun since, or the only copy of the later edit.
        const stored = readDraft(null);
        const storedText = stored && canonical(stored.doc);
        const done =
          storedText === canonical(savedDoc) ||
          stillOpen() ||
          (later && storedText === canonical(later) && readDraft(savedId));
        if (done) clearNewDraft(restoredNew.current);
      }
      void queryClient.invalidateQueries({ queryKey: ["strategy-specs-library"] });
      if (!stillOpen()) {
        // An editor that was left still opens what it saved, unless another new strategy is being written.
        const now = editorOnPage.unsavedNew?.() ?? null;
        const another = now && ![savedDoc, unsavedNewRef.current].some((doc) => doc && canonical(doc) === canonical(now));
        if (left.current && opened.current === openedBefore && !another && savedId !== routeStrategyIrId) {
          onNavigateStrategy?.(savedId);
        }
        return;
      }
      setOtherTab(null);
      setLoaded({ ...saved, ir_id: savedId });
      setBase({ doc: savedDoc, hash: saved.ir_content_hash ?? null });
      setChanged(new Set());
      setRemoteNotice(null);
      setSaves((n) => n + 1);
      if (savedId !== routeStrategyIrId) {
        savedHere.current = savedId;
        onNavigateStrategy?.(savedId);
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === "conflict" && loaded?.ir_id && stillOpen()) {
        await pullRemote();
        setError("Someone else saved first. Their changes are merged in below; review them and save again.");
      } else {
        setError(err instanceof Error ? err.message : "Save failed");
      }
      // The draft write cancelled when the save began is still wanted.
      setStoredCleared((n) => n + 1);
    } finally {
      setSaving(false);
    }
  }, [savedDoc, loaded, routeStrategyIrId, onNavigateStrategy, queryClient, pullRemote, cancelDraftWrite, flushDraftWrite]);

  // Keep unsaved edits in the browser so a reload or sign-in does not lose them (issue #419).
  // While an earlier draft is on offer the editor is hidden and the draft left alone, so
  // nothing is edited or lost until the author restores or discards it.
  const draftId = loaded?.ir_id ?? null;
  useEffect(() => {
    cancelDraftWrite();
    if (draftId || draftOffer || !dirty) setKeptElsewhere(null);
    if (draftOffer || !savedDoc || !base) return;
    if (!dirty && !draftId) {
      clearNewDraft(restoredNew.current);
      return;
    }
    if (!dirty) {
      // Another tab's unsaved edits may be stored under the same key: leave those (issue #476),
      // unless this tab took that draft as its own. Should that tab still be open, it writes its
      // edits again when the draft goes, and this tab is offered them (issue #533).
      if (!otherTab) {
        clearOwnDraft(draftId);
        const stored = readDraft(draftId);
        if (stored && adoptedDraft.current === draftContent(stored)) clearDraft(draftId);
      }
      adoptedDraft.current = null;
      return;
    }
    const draft: V3Draft = {
      doc: savedDoc,
      base: draftId ? base.doc : null,
      baseHash: draftId ? base.hash : null,
      savedAt: new Date().toISOString(),
    };
    // The same edits are stored already, perhaps by the other tab after loading this one's: writing
    // them again would only tell the other tab, which would answer in kind, over and over, and each
    // write there would cancel a newer edit waiting here to be written (issue #533).
    // This tab takes that draft as its own, so reverting here clears it even if the tab that
    // wrote it (or an earlier load of this page) is gone.
    // The same goes for a never-saved draft restored here and in the tab that wrote it: the first of
    // them to edit it goes on being kept (#1366).
    const stored = readDraft(draftId);
    if (!draftId && stored && stored.tab !== TAB_ID && canonical(stored.doc) === canonical(savedDoc)) {
      setKeptElsewhere(null);
      return;
    }
    if (draftId && !otherTab && stored && draftContent(stored) === draftContent(draft)) {
      adoptedDraft.current = draftContent(stored);
      return;
    }
    adoptedDraft.current = null;
    if (otherTab) {
      // While another tab's edits are on offer, this tab's are held, not written over theirs;
      // they are still written if this page goes away before the author chooses (issue #476).
      pendingDraft.current = { id: draftId, draft, timer: 0 };
      return;
    }
    if (!draftId && !ownsNewDraft(restoredNew.current)) {
      // Another tab's strategy has the place: say so at once and hold these edits (#1366).
      pendingDraft.current = { id: draftId, draft, timer: 0 };
      flushDraftWrite();
      return;
    }
    const timer = window.setTimeout(flushDraftWrite, DRAFT_WRITE_MS);
    pendingDraft.current = { id: draftId, draft, timer };
  }, [draftOffer, otherTab, savedDoc, base, dirty, draftId, cancelDraftWrite, flushDraftWrite, storedCleared]);

  const restoreDraft = useCallback(() => {
    const draft = draftOffer;
    const currentBase = baseRef.current;
    setDraftOffer(null);
    if (!draft || !currentBase) return;
    if (!draft.base) restoredNew.current = canonical(draft.doc);
    if (!draft.base || draft.baseHash === currentBase.hash) {
      setDoc(documentForEditing(draft.doc));
      setRemoteNotice(`Restored your unsaved changes from ${formatTime(draft.savedAt)}.`);
      return;
    }
    // The strategy was saved since the draft was kept: merge the draft's edits into it.
    const result = reconcileRemote(draft.base, draft.doc, currentBase.doc);
    setDoc(documentForEditing(result.doc));
    setChanged(new Set(result.changed));
    setPending(result.conflicts.length ? { conflicts: result.conflicts, mine: result.mine } : null);
    setRemoteNotice(
      `Restored your unsaved changes from ${formatTime(draft.savedAt)}. The strategy was saved since; ` +
        (result.conflicts.length ? "resolve the conflicts below before saving." : "your changes are merged into it."),
    );
  }, [draftOffer]);

  const draftOfferRef = useRef(draftOffer);
  draftOfferRef.current = draftOffer;

  // The same strategy open in another tab (issue #476). Its unsaved edits arrive as a draft
  // written under this strategy's key; a save there clears that draft and moves the stored
  // head, which is checked at once rather than at the next poll.
  useEffect(() => {
    if (!draftId) return;
    const key = draftKey(draftId);
    const checkHead = () => void queryClient.invalidateQueries({ queryKey: ["strategy-head", draftId] });
    const onStorage = (event: StorageEvent) => {
      if (event.key !== key) return;
      const draft = parseDraft(event.newValue);
      if (!draft) {
        // The other tab saved or discarded its edits: what it saved arrives through the head.
        setOtherTab(null);
        setStoredCleared((n) => n + 1);
        checkHead();
        return;
      }
      if (!draft.tab || draft.tab === TAB_ID) return;
      if (draftOfferRef.current) {
        // A kept draft is already on offer: offer the latest one instead of a second choice.
        setDraftOffer(draft);
        return;
      }
      if (draft.baseHash !== (baseRef.current?.hash ?? null)) checkHead();
      // A newer edit there: an earlier "Loaded" no longer says where this tab stands (issue #513).
      // The conflicts hint stays while the conflicts are open.
      setRemoteNotice((notice) => (notice === LOADED_INTO_YOURS ? null : notice));
      setOtherTab(draft);
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, [draftId, queryClient]);
  useEffect(() => setOtherTab(null), [draftId]);

  // The one place for a never-saved draft, written or cleared in another tab (#1366).
  useEffect(() => {
    if (draftId) return;
    const onStorage = (event: StorageEvent) => {
      // A null key: the whole of the browser's storage was cleared.
      if (event.key !== null && event.key !== draftKey(null)) return;
      const draft = parseDraft(event.newValue);
      // Written differently or cleared there: what is stored next isn't the draft restored here.
      if (!draft || canonical(draft.doc) !== restoredNew.current) restoredNew.current = null;
      if (draft && draftOfferRef.current) setDraftOffer(draft);
      // Edits held here are kept as soon as the place is free; until then the notice names what is in it.
      // Without any, this tab waits for its next edit, so a draft discarded elsewhere doesn't come back.
      if (pendingDraft.current?.timer === 0) flushDraftWrite();
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, [draftId, flushDraftWrite]);

  /** Merge the other tab's edits into this tab's, item by item (ADR 0026). */
  const loadOtherTab = useCallback(() => {
    const theirs = otherTab;
    const currentBase = baseRef.current;
    const currentDoc = docRef.current;
    setOtherTab(null);
    if (!theirs || !currentBase || !currentDoc) return;
    const mine = documentForSave(currentDoc);
    const result = mergeOtherTab(mine, theirs.base ?? currentBase.doc, theirs.doc);
    setDoc(documentForEditing(result.document));
    setChanged((prev) => new Set([...prev, ...result.changed]));
    if (result.conflicts.length) {
      const earlier = pendingRef.current;
      const kept = earlier?.conflicts.filter((c) => !result.conflicts.some((n) => n.key === c.key)) ?? [];
      setPending({ conflicts: [...kept, ...result.conflicts], mine: earlier?.mine ?? mine });
    }
    setRemoteNotice(
      result.conflicts.length
        ? `${LOADED_NOTICE}. Resolve the conflicts below before saving.`
        : LOADED_INTO_YOURS,
    );
  }, [otherTab]);

  // Measured against this tab: once this tab holds everything the other tab changed, there is
  // nothing to choose and the banner goes.
  const otherTabPending = useMemo(
    () => Boolean(otherTab && base && savedDoc && otherTabEdits(otherTab.base ?? base.doc, otherTab.doc, savedDoc).length),
    [otherTab, base, savedDoc],
  );
  useEffect(() => {
    if (otherTab && base && savedDoc && !otherTabPending) setOtherTab(null);
  }, [otherTab, base, savedDoc, otherTabPending]);
  const otherTabChanges = useMemo(
    () => (otherTab && base && savedDoc ? describeTabChanges(otherTab.base ?? base.doc, otherTab.doc, savedDoc, 3, authoringQuery.data?.allocation.fields) : ""),
    [otherTab, base, savedDoc, authoringQuery.data],
  );

  /** Keep this tab's edits: they are written now, and the other tab is told in turn. */
  const keepThisTab = useCallback(() => {
    setOtherTab(null);
    const currentBase = baseRef.current;
    const current = docRef.current;
    if (!draftId || !currentBase || !current) return;
    const mine = documentForSave(current);
    // A tab without edits of its own has nothing to keep, and leaves the other tab's draft stored.
    if (canonical(mine) === canonical(currentBase.doc)) return;
    cancelDraftWrite();
    writeDraft(draftId, {
      doc: mine,
      base: currentBase.doc,
      baseHash: currentBase.hash,
      savedAt: new Date().toISOString(),
    });
  }, [draftId, cancelDraftWrite]);

  const discardDraft = useCallback(() => {
    if (draftId) clearDraft(draftId);
    else if (draftOffer) clearNewDraft(canonical(draftOffer.doc));
    setDraftOffer(null);
  }, [draftId, draftOffer]);

  const commitName = useCallback((name: string) => {
    setDoc((current) => (current && current.name !== name ? { ...current, name } : current));
  }, []);

  // Screens → Use in strategy (issue #429): the screen becomes the Universe query of a new draft
  // named after it. Screens sends it already converted by the Spec (ADR 0071 rule 7, #624); a
  // screen with no version 3 form is refused there and never arrives. An unsaved draft in the way
  // is never replaced silently.
  const [pendingScreen, setPendingScreen] = useState<PendingScreen | null>(null);
  const takenHandoff = useRef<number | null>(null);
  useEffect(() => {
    if (!screenHandoff || takenHandoff.current === screenHandoff.id) return;
    takenHandoff.current = screenHandoff.id;
    const { name, query, draft } = screenHandoff;
    // Asked in Screens, the question named the stored draft.
    const stored = readDraft(null);
    const named = discardForScreen?.current ?? (stored ? canonical(stored.doc) : null);
    if (discardForScreen) discardForScreen.current = null;
    setPendingScreen({ name, query, mode: draft ? HANDOFF_MODE[draft] : "auto", named });
  }, [screenHandoff, discardForScreen]);

  const navigatedForScreen = useRef(false);
  useEffect(() => {
    if (!screenHandoff) navigatedForScreen.current = false;
  }, [screenHandoff]);
  /**
   * A screen's new draft is waiting for the served titles. Leaving meanwhile drops the screen, and
   * with it any answer to discard a draft: a later visit asks afresh.
   */
  const waitingForTitles = useRef(false);
  const handoffDone = useRef(onScreenHandoffDone);
  handoffDone.current = onScreenHandoffDone;
  useEffect(
    () => () => {
      if (waitingForTitles.current) handoffDone.current?.();
    },
    [],
  );
  useEffect(() => {
    if (!pendingScreen) waitingForTitles.current = false;
    if (!pendingScreen || !base || (loadingId && loadingId !== loaded?.ir_id)) return;
    const { mode, name, query } = pendingScreen;
    if (mode === "ask" || mode === "askDraft") return;
    if (waitingForTitles.current && routeStrategyIrId) {
      // The person opened a strategy while the titles were loading.
      setPendingScreen(null);
      onScreenHandoffDone?.();
      return;
    }
    const finish = (notice: string) => {
      setPendingScreen(null);
      navigatedForScreen.current = false;
      // Keep what a restored draft reported (a merge, conflicts) alongside the screen's notice.
      setChanged((prev) => new Set([...prev, "universe.query"]));
      setRemoteNotice((prev) => (prev ? `${prev} ${notice}` : notice));
      setActiveTab("universe");
      onScreenHandoffDone?.();
    };
    if (mode === "replace") {
      if (draftOffer) restoreDraft();
      setDoc((current) => (current ? { ...current, universe: { ...current.universe, query } } : current));
      finish(`The Universe query now comes from the screen “${name}”. Nothing else in the draft changed.`);
      return;
    }
    if (mode === "auto" && loaded?.ir_id && (draftOffer || dirty)) {
      setPendingScreen({ ...pendingScreen, mode: "ask" });
      return;
    }
    if (mode === "auto" || mode === "new") {
      if (!loaded?.ir_id) flushDraftWrite();
      const draft = neverSavedDraft();
      if (draft) {
        setPendingScreen({ ...pendingScreen, mode: "askDraft" });
        askAboutDraft({
          question: { from: "screen", screenName: name, draftName: draft.doc.name },
          onKeep: () => {
            setPendingScreen(null);
            onScreenHandoffDone?.();
          },
          onUseScreen: () => setPendingScreen({ ...pendingScreen, mode: "useDraft" }),
          onDiscard: () => setPendingScreen({ ...pendingScreen, mode: "discardDraft", named: canonical(draft.doc) }),
        });
        return;
      }
    }
    // A new draft: leave an open strategy's address first and let that load settle, so it
    // can't overwrite the new draft; then start from the screen.
    if (routeStrategyIrId) {
      if (!navigatedForScreen.current) {
        navigatedForScreen.current = true;
        flushDraftWrite(); // keep the open strategy's latest unsaved edits
        onNavigateStrategy?.(null);
      }
      return;
    }
    if (mode === "useDraft") {
      // The saved strategy just left is still shown until the kept draft is read back.
      if (!loaded?.ir_id) setPendingScreen({ ...pendingScreen, mode: "replace" });
      return;
    }
    // The notice names dollar volume by its served title, so a draft that starts with it waits for the titles.
    // Until they load nothing is made or discarded; a failed load shows the editor's own error and Try again.
    if (startsWithDollarVolume(query) && !authoringQuery.data) {
      waitingForTitles.current = true;
      return;
    }
    flushDraftWrite();
    if (mode === "discardDraft") clearNewDraft(restoredNew.current, pendingScreen.named ?? null);
    opened.current += 1;
    restoredNew.current = null;
    setDraftOffer(null);
    setPending(null);
    setLoaded(null);
    // The screen is the Universe, unchanged, with the starting rule that sells where it can be added (#431).
    const start = draftFromScreen(name, query, authoringQuery.data ? rowFieldTitles(authoringQuery.data) : undefined);
    setDoc(start.doc);
    setBase({ doc: documentForSave(blankV3Document(name)), hash: null });
    finish([`New draft from the screen “${name}”: its filters, sort and limit are the Universe query.`, ...start.notices].join(" "));
  }, [
    pendingScreen,
    base,
    loadingId,
    loaded?.ir_id,
    routeStrategyIrId,
    draftOffer,
    dirty,
    authoringQuery.data,
    restoreDraft,
    onNavigateStrategy,
    onScreenHandoffDone,
    setActiveTab,
    flushDraftWrite,
    neverSavedDraft,
    askAboutDraft,
  ]);

  const declineScreen = useCallback(() => {
    setPendingScreen(null);
    onScreenHandoffDone?.();
  }, [onScreenHandoffDone]);
  // Leaving the strategy (Back, a link) closes the question unanswered: the screen goes with it.
  const screenQuestionClosed = pendingScreen?.mode === "askDraft" && !draftQuestion;
  useEffect(() => {
    if (screenQuestionClosed) declineScreen();
  }, [screenQuestionClosed, declineScreen]);

  /** Runs `start`, after asking when it would replace a never-saved draft (#1359). */
  const startOver = (from: "blank" | "example", start: (discarded: KeptDraft | null) => void) => {
    // Finish the pending write, so the draft kept has the last edit. A saved strategy's edits are
    // written only when it is left: they may be held back from another tab's (issue #476).
    if (isNew) flushDraftWrite();
    // An earlier answer was about an earlier question.
    discardAnswer.current = null;
    opensWith.current = null;
    const draft = neverSavedDraft();
    const leave = () => {
      flushDraftWrite();
      start(draft);
    };
    if (!draft) {
      leave();
      return;
    }
    askAboutDraft({
      question: { from, draftName: draft.doc.name },
      onKeep: () => {
        if (draftOnScreen.current) return;
        const kept = neverSavedDraft() ?? draft;
        if (!routeStrategyIrId && !initialSpec?.ir_id && !draftFrom) {
          openKeptDraft(kept);
          return;
        }
        opensWith.current = kept;
        onNavigateStrategy?.(null);
      },
      onDiscard: leave,
    });
  };
  const startNew = () =>
    startOver("blank", (discarded) => {
      if (discarded) clearNewDraft(restoredNew.current, canonical(discarded.doc));
      onNavigateStrategy?.(null);
      applyDetail(null);
      // A fresh editor: the Universe counts and rows of the strategy left behind don't carry over
      // while the new one's load (#871).
      setEditorSession((n) => n + 1);
    });
  /** Nothing is replaced by asking how to begin, so nothing is asked here; the draft waits on that page. */
  const newStrategy = () => {
    if (!onNewStrategy) {
      startNew();
      return;
    }
    flushDraftWrite();
    discardAnswer.current = null;
    opensWith.current = null;
    const draft = neverSavedDraft();
    // A draft the browser couldn't store goes along, with the time this page last saw it change.
    onNewStrategy(draft && draft.savedAt === null ? { ...draft, savedAt: unsavedNewAt.current } : null);
  };

  // Whether the problems shown were found in the document now open (#852).
  const checkedIsCurrent = Boolean(savedDoc && describedDoc && canonical(describedDoc) === canonical(savedDoc));
  // Only Check's answer for this very query, with its parameters and definitions, explains a refused
  // request (#1385, #1409). An edit elsewhere (the name) leaves that answer standing; after an edit
  // to them, Check hasn't answered while it runs, and a Check that failed reports nothing.
  const queryChecked = Boolean(savedDoc && describedDoc && resultsKey(describedDoc) === resultsKey(savedDoc));
  let queryCheck: QueryCheck = validating ? "pending" : "none";
  if (queryChecked && !validateError) queryCheck = diagnosticsUnder(shownDiagnostics, "universe.query").some(isLookBack) ? "look-back" : "none";
  // Served groups count once: a blank strategy's five missing limits are one thing to do (#863).
  const problems = foundProblems ? problemCount(foundProblems, authoringQuery.data?.problem_groups) : 0;
  const canRun = Boolean(loaded?.ir_id && !dirty && diagnostics && checkedIsCurrent && !validating && !validateError && problems === 0);
  const runBlockedReason = !loaded?.ir_id
    ? "Save the strategy to run it."
    : dirty
      ? "Save your edits to run them."
      : validateError
        ? "The strategy couldn't be checked, so it can't run yet. Press Try again."
        : !diagnostics || validating
          ? "Checking the strategy…"
          : problems
            ? `Fix ${problems === 1 ? "the one thing left" : `the ${problems} things left`} to run it.`
            : undefined;
  const problemTab = foundProblems ? firstProblemTab(foundProblems) : null;

  // The strategy's last run, any revision: its dates and costs fill the dialog and "Re-run" (#436).
  // Keyed under "backtest-runs" so queuing a run anywhere refreshes it.
  const lastRunQuery = useQuery({
    queryKey: ["backtest-runs", "last-settings", loaded?.ir_id ?? null],
    enabled: Boolean(loaded?.ir_id),
    queryFn: async (): Promise<LastRunSettings | null> => {
      const runs = await fetchBacktestRuns({ irId: loaded!.ir_id!, limit: 1 });
      const last = runs[0];
      if (!last) return null;
      const job = await fetchBacktestJob(last.run_id).catch(() => null);
      return (
        lastRunSettings(job) ??
        lastRunSettings({ run_id: last.run_id, start_date: last.period_start, end_date: last.period_end })
      );
    },
  });
  const lastRun = lastRunQuery.data ?? null;
  // A version 3 run needs its starting cash and benchmark; a run that stored none can't be repeated as is.
  const canRerun = Boolean(
    canRun && lastRun?.costs && lastRun.extraEnv["initial-cash"] && lastRun.extraEnv.benchmark,
  );
  const queued = (runId: string | null | undefined) => {
    setQueuedRunId(runId ?? null);
    if (!runId) setRemoteNotice("Backtest queued. Its results are in Backtests.");
  };
  const rerun = useMutation({
    mutationFn: () =>
      submitBacktest({
        ir_id: loaded!.ir_id!,
        start_date: lastRun!.start_date,
        end_date: lastRun!.end_date,
        cost_assumptions: lastRun!.costs!,
        extra_env: lastRun!.extraEnv,
      }),
    onSuccess: (response) => {
      void queryClient.invalidateQueries({ queryKey: ["backtest-jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["backtest-runs"] });
      queued(response.run_id ?? response.job_id);
    },
  });
  const resetRerun = rerun.reset;
  // A queued notice and a re-run error belong to the strategy they were made for.
  useEffect(() => {
    setQueuedRunId(null);
    resetRerun();
  }, [loaded?.ir_id, resetRerun]);
  const isLegacy = Boolean(loaded?.ir_id) && !doc;
  const conflictCount = pending?.conflicts.length ?? 0;
  const lastSaved = loaded?.last_saved;
  const slowCheck = useSlowPending(Boolean(doc) && validating && !validateError);
  let status: string | null = null;
  if (doc) {
    const count = `${problems} thing${problems === 1 ? "" : "s"} to do`;
    if (validateError) status = "Check failed";
    else if (diagnostics == null || (!dirty && !checkedIsCurrent)) status = slowCheck ? "Checking… waiting for the server" : "Checking…";
    // Unsaved, it can't run yet even with no problems (#688 review).
    else if (isNew || dirty) status = problems ? `Not runnable: ${count}` : "Runnable once saved";
    else status = problems ? `Saved · not runnable: ${count}` : "Saved · runnable";
  }
  const opening = Boolean(loadingId) && loadingId !== loaded?.ir_id;
  const showBody = !opening && !loadError;
  const choosingScreen = pendingScreen?.mode === "ask";
  /** Editing waits until the author restores or discards an offered draft, or places a screen. */
  // A screen's new draft waiting for the served titles: the editor's own loading or error shows, not a draft on offer.
  const screenWaits =
    Boolean(pendingScreen) &&
    !["ask", "askDraft", "useDraft", "replace"].includes(pendingScreen!.mode) &&
    startsWithDollarVolume(pendingScreen!.query) &&
    !authoringQuery.data;
  const editable = showBody && !draftOffer && !choosingScreen;
  useEffect(() => {
    if (!editable || !openedCopy.current || openedCopy.current !== loaded?.ir_id) return;
    openedCopy.current = null;
    nameInputRef.current?.focus();
  }, [editable, loaded?.ir_id]);
  draftOnScreen.current = editable && isNew && dirty;

  return (
    <div className="relative flex min-h-0 flex-1 flex-col overflow-y-auto bg-surface-raised">
      {draftQuestion}
      <div className="mx-auto w-full max-w-7xl space-y-3 px-3 py-4 sm:px-6">
        {/* Two rows: the name and the actions, then one line of status. The actions wrap under the
            name on a narrow view (an open Learn sidecar, a tablet) instead of squeezing the
            name and status into a thin column. */}
        {/* Starting another strategy and the library are always in view, not only in a menu (#867). */}
        <div className="flex flex-wrap items-center gap-1.5" data-testid="strategy-start-actions">
          <Button type="button" size="sm" variant="outline" className="h-7 px-2 text-xs" onClick={newStrategy}>
            New strategy
          </Button>
          <Button type="button" size="sm" variant="ghost" className="h-7 px-2 text-xs" onClick={() => setLibraryOpen(true)}>
            Strategy library
          </Button>
        </div>
        <Card className="flex flex-col gap-1.5 px-3 py-2 shadow-none" data-testid="strategy-header">
          <div className="flex flex-wrap items-center gap-2">
            {doc && editable ? (
              <Learnable topic="glossary:strategy" id={loaded?.ir_id ? `strategy:${loaded.ir_id}` : undefined} value={doc.name || undefined}>
                <V3NameInput
                  {...focusHome("page")}
                  aria-label="Name of this strategy"
                  data-testid="strategy-name"
                  inputRef={nameInputRef}
                  value={doc.name}
                  placeholder="Name this strategy"
                  onCommit={commitName}
                  className="min-w-[10rem] max-w-full flex-none rounded border border-transparent bg-transparent px-1.5 py-0.5 text-[15px] font-semibold text-ink [field-sizing:content] hover:border-line focus:border-accent focus:outline-none"
                />
              </Learnable>
            ) : isLegacy && showBody && loaded ? (
              <h2 {...focusHome("page")} tabIndex={-1} data-testid="strategy-name" className="min-w-0 truncate px-1.5 text-[15px] font-semibold text-heading">
                {loaded.title || loaded.ir_id}
              </h2>
            ) : null}
            {/* Compact buttons, so the actions keep one row beside an open Learn sidecar at
                1024px (#704). */}
            <div className="ml-auto flex flex-wrap items-center justify-end gap-1.5 [&>button]:h-7 [&>button]:px-2 [&>button]:text-xs">
              {doc && editable ? (
                <>
                  {!canRun && runBlockedReason ? (
                    <span data-testid="run-blocked-reason" className="text-[11px] text-ink-muted">
                      {runBlockedReason}
                    </span>
                  ) : null}
                  {problems > 0 && problemTab && !dirty ? (
                    <Button type="button" variant="link" size="sm" className="h-auto px-0 text-[11px]" onClick={() => setActiveTab(problemTab)}>
                      Show problems
                    </Button>
                  ) : null}
                  <Learnable topic="glossary:backtest" id="strategy:run-backtest">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={!canRun}
                      title={canRun ? undefined : runBlockedReason}
                      onClick={() => setRunOpen(true)}
                    >
                      Run backtest
                    </Button>
                  </Learnable>
                </>
              ) : null}
              {doc && editable ? (
                <>
                  {(dirty || conflictCount > 0) && !isNew ? (
                    <Button type="button" variant="ghost" size="sm" onClick={revert} title="Discard every unsaved edit; you can undo it">
                      Revert
                    </Button>
                  ) : beforeRevert && !isNew ? (
                    <Button type="button" variant="ghost" size="sm" onClick={() => { setDoc(beforeRevert); setBeforeRevert(null); }}>
                      Undo revert
                    </Button>
                  ) : null}
                  <Learnable topic="glossary:save_strategy" id="strategy:save">
                    <Button
                      type="button"
                      size="sm"
                      onClick={() => void save()}
                      disabled={saving || conflictCount > 0 || (!dirty && !isNew)}
                      title={conflictCount ? "Resolve every conflict before saving" : undefined}
                    >
                      {saving ? "Saving…" : "Save"}
                    </Button>
                  </Learnable>
                </>
              ) : null}
              {/* Rarely used actions sit behind one menu, so the header keeps two rows beside an open
                  Learn sidecar at 1024px. New and the library are visible above (#867). */}
              {doc && editable && canRerun && lastRun ? (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button type="button" variant="ghost" size="sm" aria-label="More actions" title="More actions">
                      <MoreHorizontal className="h-4 w-4" aria-hidden="true" />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    <DropdownMenuItem
                      disabled={rerun.isPending || runOpen}
                      title={`Queue this revision from ${lastRun.start_date} to ${lastRun.end_date} with the last run's costs`}
                      onSelect={() => rerun.mutate()}
                    >
                      {rerun.isPending ? "Queuing…" : "Re-run with last settings"}
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              ) : null}
            </div>
          </div>
          <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
            <Badge variant={dirty || conflictCount ? "warning" : "muted"} className="px-2 py-0.5 text-[11px]">
              {isLegacy ? "Legacy" : opening ? "Opening…" : isNew ? "Draft" : conflictCount ? "Conflicts" : dirty ? "Unsaved changes" : "Saved"}
            </Badge>
            {loaded?.ir_id && showBody ? <IdBadge kind="strategy" id={loaded.ir_id} /> : null}
            {status && showBody ? (
              <span data-testid="strategy-status" className={problems || validateError ? "text-[11px] text-warn" : "text-[11px] text-ink-muted"}>
                {status}
              </span>
            ) : null}
            {validateError && doc && showBody ? (
              <TryAgainButton
                variant="ghost"
                className="h-6 px-2 text-[11px]"
                onClick={() => setValidateAttempt((n) => n + 1)}
                retrying={validating}
              />
            ) : null}
            {lastSaved && doc ? (
              // Shrinks before it wraps, so the status stays one line; the full text is on hover.
              <span
                data-testid="last-saved"
                className="min-w-0 flex-1 basis-24 truncate text-[10px] text-ink-muted"
                title={`Last saved by ${describeSaver(lastSaved)} on ${formatTime(lastSaved.at)}`}
              >
                Last saved by {describeSaver(lastSaved)} on {formatTime(lastSaved.at)}
              </span>
            ) : null}
          </div>
        </Card>

        {opening ? (
          <Card className="flex shadow-none">
            <PanelState testId="strategy-opening" status={{ kind: "loading", what: "this strategy", waitingOn: "the saved strategy" }} />
          </Card>
        ) : null}
        {loadError ? (
          <PanelState
            size="inline"
            testId="strategy-load-error"
            status={{
              kind: "failed",
              what: "this strategy",
              error: loadError,
              retrying: Boolean(loadingId),
              onRetry: () => setLoadAttempt((n) => n + 1),
            }}
          />
        ) : null}
        {choosingScreen && pendingScreen && showBody ? (
          <div
            role="group"
            aria-label="Use the screen in a strategy"
            data-testid="screen-handoff-choice"
            className="space-y-2 rounded border border-accent/40 bg-accent-soft px-3 py-2 text-[12px] text-ink"
          >
            <p>
              Use the screen “{pendingScreen.name}” in a strategy. You have an unsaved draft
              {draftOffer?.doc.name || doc?.name ? ` (“${draftOffer?.doc.name || doc?.name}”)` : ""}.
            </p>
            <div className="flex flex-wrap gap-2">
              <Button type="button" size="sm" onClick={() => setPendingScreen({ ...pendingScreen, mode: "replace" })}>
                Replace its Universe query
              </Button>
              <Button type="button" size="sm" variant="outline" onClick={() => setPendingScreen({ ...pendingScreen, mode: "new" })}>
                Start a new draft
              </Button>
              <Button type="button" size="sm" variant="ghost" onClick={declineScreen}>
                Cancel
              </Button>
            </div>
            <p className="text-[11px] text-ink-muted">
              A new draft leaves this strategy&apos;s unsaved changes kept in this browser.
            </p>
          </div>
        ) : null}
        {draftOffer && showBody && !choosingScreen && !screenWaits ? (
          <div
            role="status"
            data-testid="draft-offer"
            className="flex flex-wrap items-center justify-between gap-2 rounded border border-accent/40 bg-accent-soft px-3 py-2 text-[12px] text-ink"
          >
            <span>
              You have unsaved changes to {draftOffer.doc.name ? `“${draftOffer.doc.name}”` : "this strategy"} from{" "}
              {formatTime(draftOffer.savedAt)}. Restore or discard them to go on editing.
            </span>
            <span className="flex gap-2">
              <Button type="button" size="sm" onClick={restoreDraft}>
                Restore
              </Button>
              <Button type="button" size="sm" variant="ghost" onClick={discardDraft}>
                Discard
              </Button>
            </span>
          </div>
        ) : null}
        {otherTab && otherTabPending && !draftOffer && doc && showBody ? (
          <div
            role="status"
            data-testid="other-tab"
            className="flex flex-wrap items-center justify-between gap-2 rounded border border-accent/40 bg-accent-soft px-3 py-2 text-[12px] text-ink"
          >
            <span>
              {doc.name ? `“${doc.name}”` : "This strategy"} was edited in another tab
              {otherTabChanges ? ` (${otherTabChanges})` : ""}. Nothing changes here until you choose.
            </span>
            <span className="flex gap-2">
              <Button type="button" size="sm" onClick={loadOtherTab}>
                Load their edits
              </Button>
              <Button type="button" size="sm" variant="ghost" onClick={keepThisTab}>
                Keep mine
              </Button>
            </span>
          </div>
        ) : null}
        {keptElsewhere !== null && !draftOffer && doc && showBody ? (
          <div
            role="status"
            data-testid="new-draft-elsewhere"
            className="flex flex-wrap items-center justify-between gap-2 rounded border border-accent/40 bg-accent-soft px-3 py-2 text-[12px] text-ink"
          >
            <span>
              This browser is already keeping another unsaved new strategy, “{keptElsewhere}”, and it can keep only one.
              Your edits here will be lost if you reload or close this tab. Save this strategy to keep them.
            </span>
          </div>
        ) : null}
        {validateError && doc && showBody ? (
          <PanelState
            size="inline"
            testId="strategy-check-error"
            status={{
              kind: "failed",
              verb: "check",
              what: "the strategy",
              error: validateError,
              retrying: validating,
              onRetry: () => setValidateAttempt((n) => n + 1),
            }}
          />
        ) : null}
        {headQuery.isError && showBody ? (
          <PanelState
            size="inline"
            testId="strategy-head-error"
            status={{
              kind: "failed",
              verb: "check for",
              what: "saves made elsewhere",
              error: headQuery.error,
              retrying: headQuery.isFetching,
              onRetry: () => void headQuery.refetch(),
            }}
          />
        ) : null}

        {loaded?.ir_id ? (
          <StageBar
            irId={loaded.ir_id}
            current="strategy"
            runsHref={`${generateLocalePath("backtests")}?ir_id=${encodeURIComponent(loaded.ir_id)}`}
          />
        ) : null}
        {loaded?.ir_id && base?.hash ? <VersionRecords irId={loaded.ir_id} contentHash={base.hash} /> : null}
        {queuedRunId ? (
          <div
            role="status"
            data-testid="run-queued"
            className="flex flex-wrap items-center gap-2 rounded border border-accent/40 bg-accent-soft px-3 py-2 text-[12px] text-ink"
          >
            <span>Backtest queued. It runs in turn; follow it in Runs.</span>
            <Link
              to={generateLocalePath(backtestRunPath(queuedRunId).replace(/^\/+/, ""))}
              className="font-medium text-accent underline"
            >
              Open the run
            </Link>
          </div>
        ) : null}
        {rerun.isError ? (
          <div role="alert" data-testid="rerun-error" className="rounded border border-danger/30 bg-danger-soft px-3 py-2 text-[12px] text-danger">
            Could not queue the re-run: {errorText(rerun.error, "the server did not accept it.")}
          </div>
        ) : null}
        {remoteNotice ? (
          <div className="flex items-start rounded border border-accent/40 bg-accent-soft pl-3 text-[12px] text-ink">
            <div role="status" data-testid="remote-notice" className="min-w-0 flex-1 py-2">
              {remoteNotice}
            </div>
            <button
              type="button"
              aria-label="Close this message"
              onClick={closeNotice}
              className="flex h-11 w-11 shrink-0 items-center justify-center rounded text-ink-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <X aria-hidden="true" className="h-4 w-4" />
            </button>
          </div>
        ) : null}
        {pending ? <V3ConflictPanel conflicts={pending.conflicts} onResolve={resolve} allocationFields={authoringQuery.data?.allocation.fields} /> : null}
        {error ? (
          <div role="alert" className="rounded border border-danger/30 bg-danger-soft px-3 py-2 text-[12px] text-danger">
            {error}
          </div>
        ) : null}

        {isLegacy && loaded && showBody ? <StoredStrategyReadOnly spec={loaded} /> : null}

        {doc && (editable || (showBody && screenWaits)) && authoringQuery.isPending ? (
          <Card className="flex shadow-none">
            <PanelState
              testId="authoring-pending"
              status={{
                kind: "loading",
                what: "the strategy editor",
                waitingOn: "the fields and rule types the editor needs",
                onRetry: () => void authoringQuery.refetch(),
              }}
            />
          </Card>
        ) : null}
        {doc && editable && authoringQuery.data ? (
          // The condition charts' period: the last backtest's, else a new backtest's (#1143).
          <ConditionPeriodProvider
            backtestPeriod={lastRun ? { start: lastRun.start_date, end: lastRun.end_date } : null}
            pending={lastRunQuery.isLoading}
            source
          >
          <V3StrategyEditor
            key={editorSession}
            saves={saves}
            doc={doc}
            onChange={setDoc}
            authoring={authoringQuery.data}
            diagnostics={shownDiagnostics}
            queryCheck={queryCheck}
            activeTab={activeTab}
            onTabChange={setActiveTab}
            slotTabsRef={slotTabsRef}
            ruleDescriptions={shownRuleDescriptions}
            expressionDescriptions={shownExpressionDescriptions}
            highlighted={changed}
            universeResults={
              <V3UniverseResults
                doc={doc}
                authoring={authoringQuery.data}
                // The table's columns edit the query's returned fields (#833).
                onFieldsChange={(fields) =>
                  setDoc((current) =>
                    current?.universe.query
                      ? { ...current, universe: { ...current.universe, query: { ...current.universe.query, fields } } }
                      : current,
                  )
                }
                chartOrigin={
                  // Only a saved, unedited strategy is an origin: edited results aren't any save's.
                  loaded?.ir_id && !dirty
                    ? { kind: "strategy", id: loaded.ir_id, revision: strategyRevision(base?.hash) }
                    : null
                }
                // Members after the rules come from a run of exactly this saved revision (#750).
                savedRevision={loaded?.ir_id && base?.hash && !dirty ? { irId: loaded.ir_id, hash: base.hash } : null}
                view={resultsView}
                onViewChange={setResultsView}
              />
            }
          />
          </ConditionPeriodProvider>
        ) : null}
        {doc && (editable || (showBody && screenWaits)) && authoringQuery.isError && !authoringQuery.data ? (
          <PanelState
            size="inline"
            testId="authoring-error"
            status={{
              kind: "failed",
              what: "the strategy editor",
              error: authoringQuery.error,
              retrying: authoringQuery.isFetching,
              onRetry: () => void authoringQuery.refetch(),
            }}
          />
        ) : null}
      </div>

      {loaded?.ir_id ? (
        <BacktestRunSetupDialog
          open={runOpen}
          onOpenChange={setRunOpen}
          initialIrId={loaded.ir_id}
          lastRun={lastRun}
          runNotes={problems > 0 && loaded.ir_id ? { [loaded.ir_id]: `not runnable: ${problems} thing${problems === 1 ? "" : "s"} to do` } : {}}
          onQueued={(_irId, response) => queued(response.run_id ?? response.job_id)}
        />
      ) : null}
      <SpecLibraryModal
        isOpen={libraryOpen}
        onClose={() => setLibraryOpen(false)}
        onSelectSpec={(spec) => {
          if (spec.catalog_template_id || spec.schema_status !== "v3") {
            setError("Only version 3 strategies can be opened here; schema 2 items are read-only.");
            return;
          }
          if (spec.ir_id) onNavigateStrategy?.(spec.ir_id);
        }}
        onCopied={(irId) => {
          openedCopy.current = irId;
          onNavigateStrategy?.(irId);
        }}
      />
    </div>
  );
}
