import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { fetchUniverseFunnel, type UniverseFunnel, type UniverseFunnelLine } from "../../api/universeFunnel";
import { cn } from "../../lib/utils";
import { useLearn } from "../../learn/LearnProvider";
import type { V3Document } from "./v3Document";

const count = (n: number) => n.toLocaleString("en-US");

/** "412 matched, limit keeps 50", or "412 matched" when the limit cuts nothing. */
export function describeMatched(funnel: Pick<UniverseFunnel, "matched" | "limit">): string {
  if (funnel.limit != null && funnel.matched > funnel.limit) {
    return `${count(funnel.matched)} matched, limit keeps ${count(funnel.limit)}`;
  }
  return `${count(funnel.matched)} matched`;
}

/** What the funnel counts: the document as of `docKey`, on the results' session. */
export type FunnelTarget = { doc: V3Document; docKey: string; asOf: string };

function useFunnelQuery(target: FunnelTarget) {
  return useQuery({
    queryKey: ["v3-universe-funnel", target.docKey, target.asOf],
    // A newer date or edit cancels the scan for the old one.
    queryFn: ({ signal }) => fetchUniverseFunnel(target.doc, target.asOf, signal),
    // The editor's counts and the table's line share the request: a second reader arriving must
    // not rerun a scan that failed (it may have hit the time limit); Retry does.
    enabled: (query) => Boolean(target.doc.universe.query && target.asOf) && query.state.status !== "error",
    staleTime: 60_000,
    placeholderData: keepPreviousData,
    retry: false,
    retryOnMount: false,
  });
}

/** What the counts depend on in the query: its filter, and its limit for "keeps N of M". */
type CountedQuery = { where: string; limit: string };
const counted = (doc: Pick<V3Document, "universe"> | null | undefined): CountedQuery => ({
  where: JSON.stringify(doc?.universe.query?.where ?? null),
  limit: JSON.stringify(doc?.universe.query?.limit ?? null),
});

type FunnelContext = {
  target: FunnelTarget | null;
  setTarget: (target: FunnelTarget | null) => void;
  /** The query as the person is editing it, so counts of an older version never pass as current. */
  live: CountedQuery;
};
const Context = createContext<FunnelContext | null>(null);

/**
 * Shares the Universe funnel between the results, which pick the session, and the query editor,
 * which shows each condition's counts beside it (#833). One request serves both.
 */
export function UniverseFunnelProvider({ doc, children }: { doc: V3Document; children: ReactNode }) {
  const [target, setTarget] = useState<FunnelTarget | null>(null);
  const { where, limit } = counted(doc);
  const value = useMemo(() => ({ target, setTarget, live: { where, limit } }), [target, where, limit]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

/** The results say what to count: this document on this session, or nothing (no session). */
export function usePublishFunnelTarget(doc: V3Document, docKey: string, asOf: string | null) {
  const setTarget = useContext(Context)?.setTarget;
  useEffect(() => {
    setTarget?.(asOf ? { doc, docKey, asOf } : null);
    // `doc` is the document as of `docKey`, so the key stands for it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [setTarget, docKey, asOf]);
  useEffect(() => () => setTarget?.(null), [setTarget]);
}

type Funnel = {
  target: FunnelTarget;
  query: ReturnType<typeof useFunnelQuery>;
  funnel: UniverseFunnel | null;
  /** The counted filter differs from the one on screen (an edit not yet counted, #834 review). */
  whereChanged: boolean;
  limitChanged: boolean;
};

/**
 * Renders `children` with the funnel the results asked for; nothing outside a provider or before
 * the results know their session, so the editor alone makes no request (#833).
 */
function WithFunnel({ children }: { children: (funnel: Funnel) => ReactNode }) {
  const context = useContext(Context);
  return context?.target ? <FunnelFor target={context.target} live={context.live}>{children}</FunnelFor> : null;
}

function FunnelFor({ target, live, children }: { target: FunnelTarget; live: CountedQuery; children: (funnel: Funnel) => ReactNode }) {
  const query = useFunnelQuery(target);
  const shown = useMemo(() => counted(target.doc), [target.doc]);
  const whereChanged = shown.where !== live.where;
  const limitChanged = whereChanged || shown.limit !== live.limit;
  return <>{children({ target, query, funnel: query.data ?? null, whereChanged, limitChanged })}</>;
}

const counting = (testId: string) => (
  <span data-testid={testId} className="text-[11px] text-ink-faint">
    counting…
  </span>
);

/**
 * The funnel's one line at the top of the result table (#750): "412 matched, limit keeps 50".
 * It counts the query only; membership after the rules is not claimed here.
 */
export function V3UniverseFunnelLine({ target }: { target: FunnelTarget }) {
  // The same request as the query editor's counts: one cache entry serves both.
  const query = useFunnelQuery(target);
  const funnel = query.data;
  if (!funnel) {
    return (
      <span data-testid="v3-universe-funnel-line" className="text-ink-muted">
        {query.isError ? "Could not count the funnel" : "Counting…"}
      </span>
    );
  }
  return (
    <span data-testid="v3-universe-funnel-line" className="font-semibold text-ink">
      {describeMatched(funnel)}
    </span>
  );
}

/** The served Universe topic that explains left, alone and unknown (#833). */
const COUNTS_TOPIC = "slot:universe.funnel";

/** Numbers that open the topic explaining them (#833); plain text outside Learn. */
function CountsButton({ children, className, testId, label }: { children: ReactNode; className?: string; testId?: string; label?: string }) {
  const learn = useLearn();
  const classes = cn("tabular-nums", className);
  if (!learn) {
    return (
      <span data-testid={testId} className={classes}>
        {children}
      </span>
    );
  }
  return (
    <button
      type="button"
      data-learn-pass=""
      data-testid={testId}
      aria-label={label}
      title="What these counts mean"
      className={cn(classes, "rounded text-left hover:text-ink hover:underline focus:outline-none focus-visible:ring-1 focus-visible:ring-accent")}
      onClick={() => {
        if (!learn.enabled) learn.setEnabled(true);
        learn.open(COUNTS_TOPIC);
      }}
    >
      {children}
    </button>
  );
}

function longDay(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!m) return iso;
  return new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

/** The results' session picker, which the scanned line's date scrolls to. */
export const SESSION_PICKER_ID = "v3-universe-session-picker";

/**
 * Above the conditions (#833): "12,517 scanned · counts for 4 Dec 2026", "counting…" while a
 * recount runs, or "Couldn't count; retry" on an error. Nothing outside a provider.
 */
export function FunnelScannedLine() {
  return <WithFunnel>{(f) => <ScannedLine {...f} />}</WithFunnel>;
}

function ScannedLine({ target, query, funnel, whereChanged }: Funnel) {
  if (query.isError) {
    return (
      <p data-testid="query-funnel-scanned" className="text-[11px] text-warn">
        <button type="button" data-learn-pass="" className="hover:underline" onClick={() => void query.refetch()}>
          Couldn&rsquo;t count; retry
        </button>
      </p>
    );
  }
  return (
    <p data-testid="query-funnel-scanned" className="text-[11px] text-ink-muted">
      {funnel ? (
        <CountsButton className={cn((query.isFetching || whereChanged) && "opacity-50")}>{count(funnel.rows_scanned)} scanned</CountsButton>
      ) : null}
      {funnel ? " · " : null}
      <button
        type="button"
        data-learn-pass=""
        className="hover:text-ink hover:underline"
        onClick={() => document.getElementById(SESSION_PICKER_ID)?.scrollIntoView({ block: "center", behavior: "smooth" })}
      >
        counts for {longDay(target.asOf)}
      </button>
      {query.isFetching || whereChanged ? <span className="text-ink-faint"> · counting…</span> : null}
    </p>
  );
}

function lineText(line: UniverseFunnelLine) {
  return (
    <>
      {count(line.after)} left ·{" "}
      {line.redundant || line.removes_alone === 0 ? "none alone" : `−${count(line.removes_alone)} alone`}
      {line.unknown > 0 ? ` · ${count(line.unknown)} unknown` : ""}
    </>
  );
}

/** One condition's counts (#833): "645 left · −13 alone · 111 unknown"; muted when it removes none. */
export function ConditionCounts({ path }: { path: string }) {
  return <WithFunnel>{(f) => <ConditionCountsOf path={path} {...f} />}</WithFunnel>;
}

function ConditionCountsOf({ path, query, funnel, whereChanged }: Funnel & { path: string }) {
  if (query.isError) return null;
  // After an edit, counts matched by path may belong to another condition: none show until the
  // edited filter is counted (#834 review).
  if (whereChanged) return counting("query-condition-counting");
  const line = funnel?.lines.find((l) => l.path === path);
  if (!line) return query.isFetching ? counting("query-condition-counting") : null;
  const quiet = line.redundant || line.removes_alone === 0;
  return (
    <CountsButton
      testId="query-condition-counts"
      className={cn("shrink-0 text-[11px]", quiet ? "text-ink-faint" : "text-ink-muted", query.isFetching && "opacity-50")}
    >
      {lineText(line)}
    </CountsButton>
  );
}

/** A query that isn't one top-level `all`: its total, "442 matched". */
export function MatchedCounts() {
  return <WithFunnel>{(f) => <MatchedCountsOf {...f} />}</WithFunnel>;
}

function MatchedCountsOf({ query, funnel, whereChanged }: Funnel) {
  if (whereChanged && !query.isError) return counting("query-condition-counting");
  if (!funnel || query.isError) return null;
  return (
    <CountsButton testId="query-condition-counts" className={cn("shrink-0 text-[11px] text-ink-muted", query.isFetching && "opacity-50")}>
      {count(funnel.matched)} matched
    </CountsButton>
  );
}

/** Beside Keep the top (#833): "keeps 50 of 442". */
export function LimitCounts() {
  return <WithFunnel>{(f) => <LimitCountsOf {...f} />}</WithFunnel>;
}

function LimitCountsOf({ query, funnel, limitChanged }: Funnel) {
  if (limitChanged && !query.isError) return counting("query-limit-counting");
  if (!funnel || query.isError) return null;
  const kept = funnel.limit != null ? Math.min(funnel.limit, funnel.matched) : funnel.matched;
  return (
    <CountsButton testId="query-limit-counts" className={cn("text-[11px] text-ink-muted", query.isFetching && "opacity-50")}>
      keeps {count(kept)} of {count(funnel.matched)}
    </CountsButton>
  );
}
