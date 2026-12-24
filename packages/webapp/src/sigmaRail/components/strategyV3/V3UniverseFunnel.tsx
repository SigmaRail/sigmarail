import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { fetchUniverseFunnel, type UniverseFunnel } from "../../api/universeFunnel";
import { formatNumber } from "../../lib/format";
import { PROBLEM_LOOK } from "../ruleFieldPicker/FieldNotice";
import { hasEmptySortKey, isEmptySortKey, placeShows, type PlaceShows, type QueryCheck } from "./LookBackProblems";
import type { V3Document } from "./v3Document";
import type { FunnelDatePicker, QueryCounts } from "./V3QueryEditor";

export type { FunnelDatePicker } from "./V3QueryEditor";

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

/** A funnel with what it counted: the filter, the limit, the session (#1091) and its whole count key. */
type CountedFunnel = UniverseFunnel & { counted: CountedQuery & { asOf: string; key: string } };

/**
 * Whether a count still holds for what is on screen: made for everything the count depends on
 * (`liveKey`) and on the session asked for. The one comparison, for the editor's counts and the
 * table's line alike (#1409).
 */
function countHolds(funnel: CountedFunnel | null | undefined, liveKey: string, asOf: string): boolean {
  return Boolean(funnel) && funnel?.counted.key === liveKey && funnel?.counted.asOf === asOf;
}

/**
 * `paused`: nothing is asked, whatever the target. A sort key of the query on screen is empty, or
 * the query on screen has moved on from the target, whose count would be thrown away once the target follows.
 */
function useFunnelQuery(target: FunnelTarget, paused: boolean) {
  return useQuery({
    queryKey: ["v3-universe-funnel", target.docKey, target.asOf],
    // A newer date or edit cancels the scan for the old one.
    queryFn: async ({ signal }): Promise<CountedFunnel> => ({
      ...(await fetchUniverseFunnel(target.doc, target.asOf, signal)),
      counted: { ...counted(target.doc), asOf: target.asOf, key: countKey(target.doc) },
    }),
    // The editor's counts and the table's line share the request: a second reader arriving must
    // not rerun a scan that failed (it may have hit the time limit); Try again does.
    // A query with an empty sort key is refused whole, so nothing is asked while it has one.
    enabled: (query) =>
      Boolean(target.doc.universe.query && target.asOf) &&
      !paused &&
      !hasEmptySortKey(target.doc.universe.query) &&
      query.state.status !== "error",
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
 * What a count is asked for, as one key (#1409): the source, the filter, the limit, what each sort
 * key reads, the parameters and the definitions. A sort key that looks back makes the count read
 * more past sessions, so what a key reads is part of it; its direction changes no count, and a
 * key still empty reads nothing. The returned columns are left out on purpose: the server's count
 * reads them (#1415), but a column edit must not run the scan again (#834 review). The results
 * publish their target under this key, settled; the provider compares it with the query on screen.
 */
export function countKey(doc: Pick<V3Document, "universe" | "params" | "defs">): string {
  const query = doc.universe.query;
  return JSON.stringify({
    from: query?.from,
    where: query?.where,
    limit: query?.limit,
    order: (query?.order_by ?? []).filter((key) => !isEmptySortKey(key)).map((key) => key.expr),
    params: doc.params,
    defs: doc.defs,
  });
}

/** What the rows and the membership history are asked for, as one key: the whole query, the parameters and the definitions. */
export const resultsKey = (doc: Pick<V3Document, "universe" | "params" | "defs">): string =>
  JSON.stringify({ query: doc.universe.query, params: doc.params, defs: doc.defs });

/** Where the funnel's request stands, as the reader last saw it. */
type FunnelRead = {
  key: string;
  data: CountedFunnel | null;
  /** Its failure, or null. */
  error: unknown;
  fetching: boolean;
  retry: () => void;
};

/** One funnel request: the document as of its key, on its session. */
const targetKey = (target: FunnelTarget) => `${target.docKey}|${target.asOf}`;

type FunnelContext = {
  target: FunnelTarget | null;
  setTarget: (target: FunnelTarget | null) => void;
  picker: FunnelDatePicker | null;
  setPicker: (picker: FunnelDatePicker | null) => void;
  /** The query as the person is editing it, so counts of an older version never pass as current. */
  live: CountedQuery;
  /** The query on screen, and its count's key. */
  query: V3Document["universe"]["query"];
  liveKey: string;
  check: QueryCheck;
  read: FunnelRead | null;
};
const Context = createContext<FunnelContext | null>(null);

/**
 * Shares the Universe funnel between the results, which pick the session, and the query editor,
 * which shows each condition's counts beside it (#833). One request serves both.
 */
export function UniverseFunnelProvider({
  doc,
  check = "none",
  children,
}: {
  doc: V3Document;
  /** What Check says of the query on screen; a page with no Check leaves it out. */
  check?: QueryCheck;
  children: ReactNode;
}) {
  const [target, setTarget] = useState<FunnelTarget | null>(null);
  const [picker, setPicker] = useState<FunnelDatePicker | null>(null);
  const [read, setRead] = useState<FunnelRead | null>(null);
  const { where, limit } = counted(doc);
  const liveKey = countKey(doc);
  const query = doc.universe.query;
  const value = useMemo(
    () => ({ target, setTarget, picker, setPicker, live: { where, limit }, query, liveKey, check, read }),
    // `query` is read for its sort keys only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [target, picker, where, limit, liveKey, JSON.stringify(query?.order_by ?? null), check, read],
  );
  return (
    <Context.Provider value={value}>
      {/* The request exists only once the results name a session: the editor alone makes none (#833). */}
      {target ? <FunnelReader target={target} paused={hasEmptySortKey(query) || countKey(target.doc) !== liveKey} onRead={setRead} /> : null}
      {children}
    </Context.Provider>
  );
}

/** Reads the funnel of `target` for the provider; renders nothing. */
function FunnelReader({
  target,
  paused,
  onRead,
}: {
  target: FunnelTarget;
  paused: boolean;
  onRead: (read: FunnelRead | null) => void;
}) {
  const { data, error, isError, isFetching, refetch } = useFunnelQuery(target, paused);
  const failure = isError ? error : null;
  useEffect(() => {
    onRead({ key: targetKey(target), data: data ?? null, error: failure, fetching: isFetching, retry: () => void refetch() });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onRead, data, failure, isFetching, refetch, target.docKey, target.asOf]);
  useEffect(() => () => onRead(null), [onRead]);
  return null;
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

/** What Check says of the query on screen, as the provider around was told; "none" outside one. */
export function useQueryCheck(): QueryCheck {
  return useContext(Context)?.check ?? "none";
}

/**
 * The Universe query's counts for the query editor's rows (#833, #1141), from the funnel the
 * results asked for; null outside a provider or before the results know their session, so the
 * editor alone makes no request (#833).
 */
export function useUniverseQueryCounts(): QueryCounts | null {
  const context = useContext(Context);
  const target = context?.target;
  if (!context || !target) return null;
  // A read of an earlier target says nothing of this one's request: its failure isn't this one's
  // (#1141 review), and this one's request is starting.
  const read = context.read?.key === targetKey(target) ? context.read : null;
  const data = read?.data ?? context.read?.data ?? null;
  // What the shown counts were counted for: the data's own stamp, or the target before any arrive.
  // Compared with the target and the live query here, so an edit or a new date never shows the
  // last counts beside it, even before the reader reports (#834 review, #1091).
  const stamp = data?.counted ?? { ...counted(target.doc), asOf: target.asOf, key: countKey(target.doc) };
  const otherSession = stamp.asOf !== target.asOf;
  const whereChanged = stamp.where !== context.live.where || otherSession;
  const limitChanged = whereChanged || stamp.limit !== context.live.limit;
  // The target follows the query on screen once typing settles; until then the count is of a query before the edit.
  const asked = countKey(target.doc) === context.liveKey;
  const shows = placeShows("count", {
    query: context.query,
    asked,
    error: read?.error ?? null,
    check: context.check,
    // Everything the count depends on, not only the filter and the limit: a parameter, a definition,
    // the source or another key's field may have changed while a key is empty.
    holds: countHolds(data, context.liveKey, target.asOf),
  });
  return {
    asOf: target.asOf,
    picker: context.picker,
    funnel: data,
    failed: shows.kind === "failed",
    waits: shows.kind === "waits" ? shows.message : null,
    // Until the reader reports, the request is starting; a failure of a query before the edit is loading again.
    fetching: (read?.fetching ?? true) || shows.kind === "loading",
    whereChanged,
    limitChanged,
    retry: read?.retry ?? (() => undefined),
  };
}

/** What the table's count line shows for `target`, by the one rule. */
function useFunnelLine(target: FunnelTarget): { funnel: CountedFunnel | undefined; shows: PlaceShows } {
  const context = useContext(Context);
  // The same request as the query editor's counts: one cache entry serves both.
  const onScreen = context ? context.query : target.doc.universe.query;
  const query = useFunnelQuery(target, hasEmptySortKey(onScreen) || Boolean(context && countKey(target.doc) !== context.liveKey));
  const funnel = query.data;
  const shows = placeShows("count", {
    query: onScreen,
    asked: !context || countKey(target.doc) === context.liveKey,
    error: query.isError ? query.error : null,
    check: context?.check ?? "none",
    holds: countHolds(funnel, context ? context.liveKey : countKey(target.doc), target.asOf),
  });
  return { funnel, shows };
}

/**
 * The funnel's one line at the top of the result table (#750): "412 matched, limit keeps 50".
 * It counts the query only; membership after the rules is not claimed here.
 */
export function V3UniverseFunnelLine({ target }: { target: FunnelTarget }) {
  const { funnel, shows } = useFunnelLine(target);
  if (shows.kind === "waits") {
    return (
      <span data-testid="v3-universe-funnel-line" className={`inline-block ${PROBLEM_LOOK}`}>
        {shows.message}
      </span>
    );
  }
  if (!funnel) {
    return (
      <span data-testid="v3-universe-funnel-line" className="text-ink-muted">
        {shows.kind === "failed" ? "Couldn't count the funnel." : "Counting…"}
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
export const UNIVERSE_COUNTS_TOPIC = "slot:universe.funnel";

/** The results' session picker, beside the result table. */
export const SESSION_PICKER_ID = "v3-universe-session-picker";
