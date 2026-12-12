import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { fetchUniverseFunnel, type UniverseFunnel, type UniverseFunnelLine } from "../../api/universeFunnel";
import { cn } from "../../lib/utils";
import { useLearn } from "../../learn/LearnProvider";
import { formatDate, formatNumber } from "../../lib/format";
import type { V3Document } from "./v3Document";

const count = (n: number) => formatNumber(n);

/** "412 matched, limit keeps 50", or "412 matched" when the limit cuts nothing. */
export function describeMatched(funnel: Pick<UniverseFunnel, "matched" | "limit">): string {
  if (funnel.limit != null && funnel.matched > funnel.limit) {
    return `${count(funnel.matched)} matched, limit keeps ${count(funnel.limit)}`;
  }
  return `${count(funnel.matched)} matched`;
}

/** What the funnel counts: the document as of `docKey`, on the results' session. */
export type FunnelTarget = { doc: V3Document; docKey: string; asOf: string };

/** A funnel with what it counted: the filter, the limit and the session (#1091). */
type CountedFunnel = UniverseFunnel & { counted: CountedQuery & { asOf: string } };

function useFunnelQuery(target: FunnelTarget) {
  return useQuery({
    queryKey: ["v3-universe-funnel", target.docKey, target.asOf],
    // A newer date or edit cancels the scan for the old one.
    queryFn: async ({ signal }): Promise<CountedFunnel> => ({
      ...(await fetchUniverseFunnel(target.doc, target.asOf, signal)),
      counted: { ...counted(target.doc), asOf: target.asOf },
    }),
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

/**
 * The results' session picker (#1091): the date the person picked, if any, the latest session,
 * and the setter. The scanned line's date and the results' picker are one state.
 */
export type FunnelDatePicker = { value: string; latest: string; pinned: boolean; pick: (date: string | null) => void };

type FunnelContext = {
  target: FunnelTarget | null;
  setTarget: (target: FunnelTarget | null) => void;
  picker: FunnelDatePicker | null;
  setPicker: (picker: FunnelDatePicker | null) => void;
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
  const [picker, setPicker] = useState<FunnelDatePicker | null>(null);
  const { where, limit } = counted(doc);
  const value = useMemo(
    () => ({ target, setTarget, picker, setPicker, live: { where, limit } }),
    [target, picker, where, limit],
  );
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

/** The results say what to count: this document on this session, or nothing (no session). */
export function usePublishFunnelTarget(doc: V3Document, docKey: string, asOf: string | null, picker?: FunnelDatePicker | null) {
  const context = useContext(Context);
  const setTarget = context?.setTarget;
  const setPicker = context?.setPicker;
  useEffect(() => {
    setTarget?.(asOf ? { doc, docKey, asOf } : null);
    // `doc` is the document as of `docKey`, so the key stands for it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [setTarget, docKey, asOf]);
  useEffect(() => () => setTarget?.(null), [setTarget]);
  const { value, latest, pinned, pick } = picker ?? {};
  useEffect(() => {
    setPicker?.(pick && value != null && latest != null ? { value, latest, pinned: Boolean(pinned), pick } : null);
  }, [setPicker, value, latest, pinned, pick]);
  useEffect(() => () => setPicker?.(null), [setPicker]);
}

type Funnel = {
  target: FunnelTarget;
  picker: FunnelDatePicker | null;
  query: ReturnType<typeof useFunnelQuery>;
  funnel: UniverseFunnel | null;
  /**
   * The counts shown were counted for another filter or session than the one on screen: an edit
   * or a move not yet counted (#834 review, #1091), or the last date's counts while the new date's
   * load. No row shows them beside the new order.
   */
  whereChanged: boolean;
  limitChanged: boolean;
};

/**
 * Renders `children` with the funnel the results asked for; nothing outside a provider or before
 * the results know their session, so the editor alone makes no request (#833).
 */
function WithFunnel({ children }: { children: (funnel: Funnel) => ReactNode }) {
  const context = useContext(Context);
  return context?.target ? (
    <FunnelFor target={context.target} picker={context.picker} live={context.live}>
      {children}
    </FunnelFor>
  ) : null;
}

function FunnelFor({
  target,
  picker,
  live,
  children,
}: {
  target: FunnelTarget;
  picker: FunnelDatePicker | null;
  live: CountedQuery;
  children: (funnel: Funnel) => ReactNode;
}) {
  const query = useFunnelQuery(target);
  // What the shown counts were counted for: the data's own stamp, or the target before any arrive.
  const stamp = query.data?.counted ?? { ...counted(target.doc), asOf: target.asOf };
  const otherSession = stamp.asOf !== target.asOf;
  const whereChanged = stamp.where !== live.where || otherSession;
  const limitChanged = whereChanged || stamp.limit !== live.limit;
  return <>{children({ target, picker, query, funnel: query.data ?? null, whereChanged, limitChanged })}</>;
}

const counting = (testId: string) => (
  <span data-testid={testId} className="text-[11px] text-ink-faint">
    Counting…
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
        {query.isError ? "Couldn't count the funnel." : "Counting…"}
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
      onClick={(event) => learn.explain(COUNTS_TOPIC, undefined, event.currentTarget)}
    >
      {children}
    </button>
  );
}

/** An ISO day as every Studio page writes dates (#1003); the text itself when it isn't one. */
function longDay(iso: string): string {
  return /^\d{4}-\d{2}-\d{2}/.test(iso) ? formatDate(iso.slice(0, 10)) : iso;
}

/** The results' session picker, beside the result table. */
export const SESSION_PICKER_ID = "v3-universe-session-picker";

/**
 * Above the conditions (#833): "12,517 scanned · counts for 4 Dec 2026", "Counting…" while a
 * recount runs, or "Couldn't count; retry" on an error. The date is the date picker (#1091).
 * Nothing outside a provider.
 */
export function FunnelScannedLine() {
  return <WithFunnel>{(f) => <ScannedLine {...f} />}</WithFunnel>;
}

function ScannedLine({ target, picker, query, funnel, whereChanged }: Funnel) {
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
    <div data-testid="query-funnel-scanned" className="relative text-[11px] text-ink-muted">
      {funnel ? (
        <CountsButton className={cn((query.isFetching || whereChanged) && "opacity-50")}>{count(funnel.rows_scanned)} scanned</CountsButton>
      ) : null}
      {funnel ? " · " : null}
      <CountsDate asOf={target.asOf} picker={picker} />
      {query.isFetching || whereChanged ? <span className="text-ink-faint"> · Counting…</span> : null}
    </div>
  );
}

/**
 * "counts for 10 Dec 2026 ▾": the date opens a picker that is the results' session picker, so
 * changing either changes both (#1091). Plain text when the results give no picker.
 */
function CountsDate({ asOf, picker }: { asOf: string; picker: FunnelDatePicker | null }) {
  const [open, setOpen] = useState(false);
  if (!picker) return <span>counts for {longDay(asOf)}</span>;
  const choose = (date: string | null) => {
    picker.pick(date);
    setOpen(false);
  };
  return (
    <>
      <button
        type="button"
        data-learn-pass=""
        data-testid="query-counts-date"
        aria-haspopup="dialog"
        aria-expanded={open}
        className="rounded hover:text-ink hover:underline focus:outline-none focus-visible:ring-1 focus-visible:ring-accent"
        onClick={() => setOpen((o) => !o)}
      >
        counts for {longDay(asOf)} <span aria-hidden="true">▾</span>
      </button>
      {open ? (
        <div
          role="dialog"
          aria-label="Counts date"
          data-testid="query-counts-date-picker"
          className="absolute left-0 top-full z-20 mt-1 flex items-center gap-2 rounded border border-line bg-surface p-2 shadow-md"
          onKeyDown={(event) => {
            if (event.key === "Escape") setOpen(false);
          }}
        >
          <input
            type="date"
            autoFocus
            aria-label="Counts date"
            className="rounded border border-line bg-background px-1.5 py-0.5 font-mono text-[11px] text-ink"
            value={picker.value}
            max={picker.latest || undefined}
            onChange={(event) => choose(event.target.value || null)}
          />
          {picker.pinned ? (
            <button type="button" data-learn-pass="" className="text-accent hover:underline" onClick={() => choose(null)}>
              Back to latest
            </button>
          ) : null}
        </div>
      ) : null}
    </>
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

/** The end of the Keep row (#833, #1091): "Keep top 50 of 442" ends "of 442", the rows matched. */
export function LimitCounts() {
  return <WithFunnel>{(f) => <LimitCountsOf {...f} />}</WithFunnel>;
}

function LimitCountsOf({ query, funnel, limitChanged }: Funnel) {
  if (limitChanged && !query.isError) return counting("query-limit-counting");
  if (!funnel || query.isError) return null;
  return (
    <CountsButton testId="query-limit-counts" className={cn("text-ink-muted", query.isFetching && "opacity-50")}>
      of {count(funnel.matched)}
    </CountsButton>
  );
}
