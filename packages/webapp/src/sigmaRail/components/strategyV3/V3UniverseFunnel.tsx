import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { fetchUniverseFunnel, type UniverseFunnel } from "../../api/universeFunnel";
import { isNotCompilable } from "../../api/httpErrors";
import { formatNumber } from "../../lib/format";
import { LOOK_BACK_WAITS } from "./LookBackProblems";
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
    // not rerun a scan that failed (it may have hit the time limit); Try again does.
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

/** Where the funnel's request stands, as the reader last saw it. */
type FunnelRead = {
  key: string;
  data: CountedFunnel | null;
  failed: boolean;
  /** It failed because the query doesn't compile. */
  notCompilable: boolean;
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
  read: FunnelRead | null;
};
const Context = createContext<FunnelContext | null>(null);

/**
 * Shares the Universe funnel between the results, which pick the session, and the query editor,
 * which shows each condition's counts beside it (#833). One request serves both.
 */
export function UniverseFunnelProvider({ doc, children }: { doc: V3Document; children: ReactNode }) {
  const [target, setTarget] = useState<FunnelTarget | null>(null);
  const [picker, setPicker] = useState<FunnelDatePicker | null>(null);
  const [read, setRead] = useState<FunnelRead | null>(null);
  const { where, limit } = counted(doc);
  const value = useMemo(
    () => ({ target, setTarget, picker, setPicker, live: { where, limit }, read }),
    [target, picker, where, limit, read],
  );
  return (
    <Context.Provider value={value}>
      {/* The request exists only once the results name a session: the editor alone makes none (#833). */}
      {target ? <FunnelReader target={target} onRead={setRead} /> : null}
      {children}
    </Context.Provider>
  );
}

/** Reads the funnel of `target` for the provider; renders nothing. */
function FunnelReader({ target, onRead }: { target: FunnelTarget; onRead: (read: FunnelRead | null) => void }) {
  const { data, error, isError, isFetching, refetch } = useFunnelQuery(target);
  const notCompilable = isError && isNotCompilable(error);
  useEffect(() => {
    onRead({ key: targetKey(target), data: data ?? null, failed: isError, notCompilable, fetching: isFetching, retry: () => void refetch() });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onRead, data, isError, notCompilable, isFetching, refetch, target.docKey, target.asOf]);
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

/**
 * The Universe query's counts for the query editor's rows (#833, #1141), from the funnel the
 * results asked for; null outside a provider or before the results know their session, so the
 * editor alone makes no request (#833). `lookBackProblem`: Check reports one on this query, so a
 * count refused as not compilable waits for it (#1385); a page with no Check leaves it out.
 */
export function useUniverseQueryCounts(lookBackProblem = false): QueryCounts | null {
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
  const stamp = data?.counted ?? { ...counted(target.doc), asOf: target.asOf };
  const otherSession = stamp.asOf !== target.asOf;
  const whereChanged = stamp.where !== context.live.where || otherSession;
  return {
    asOf: target.asOf,
    picker: context.picker,
    funnel: data,
    failed: read?.failed ?? false,
    waitsForLookBack: lookBackProblem && Boolean(read?.notCompilable),
    // Until the reader reports, the request is starting.
    fetching: read?.fetching ?? true,
    whereChanged,
    limitChanged: whereChanged || stamp.limit !== context.live.limit,
    retry: read?.retry ?? (() => undefined),
  };
}

/**
 * The funnel's one line at the top of the result table (#750): "412 matched, limit keeps 50".
 * It counts the query only; membership after the rules is not claimed here. `lookBackProblem` as
 * for `useUniverseQueryCounts` (#1385).
 */
export function V3UniverseFunnelLine({ target, lookBackProblem = false }: { target: FunnelTarget; lookBackProblem?: boolean }) {
  // The same request as the query editor's counts: one cache entry serves both.
  const query = useFunnelQuery(target);
  const funnel = query.data;
  if (!funnel) {
    const failure = lookBackProblem && isNotCompilable(query.error) ? LOOK_BACK_WAITS.count : "Couldn't count the funnel.";
    return (
      <span data-testid="v3-universe-funnel-line" className="text-ink-muted">
        {query.isError ? failure : "Counting…"}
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
