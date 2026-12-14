/**
 * A version 3 trade's decisions in the trade window (#1212): what each slot decided for the ticker,
 * read from the run's record through runFacts (ADR 0061), from the signal behind the entry to the
 * last exit. Sessions where nothing changed for the ticker are left out.
 */

import { useCallback, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@sb/webapp-core/components/ui/button";

import { fetchRunFacts, type RunFacts, type RunFactsUnreadable, type RunFactsView } from "../../api/runFacts";
import { SERVER_UNREADABLE } from "../../api/httpErrors";
import { formatDate, plural } from "../../lib/format";
import { fieldName } from "../../lib/servedTitle";
import { useAuthoring } from "../../lib/useAuthoring";
import { errorText } from "../RequestState";
import { IdBadge } from "../IdBadge";
import { describeAction } from "../runSlots/RunRiskTab";
import { useRuleName, useRuleNamesStatus } from "../runSlots/ruleNames";
import type { SlotRow } from "../runSlots/runSlotModel";
import type { V3Authoring } from "../strategyV3/v3Document";
import {
  DECISION_SLOTS,
  decisionEntries,
  findEntry,
  sessionBefore,
  startSession,
  valueWords,
  type DecisionEntry,
  type DecisionRows,
  type DecisionSlot,
  type DecisionWords,
} from "./tradeDecisionEntries";

const SLOT_LABELS: Record<DecisionSlot, string> = {
  universe: "Universe",
  alpha: "Alpha",
  portfolio: "Portfolio",
  risk: "Risk",
  execution: "Execution",
};

/** How far back the signal behind an entry is looked for: within one page of 260 sessions. */
const SIGNAL_REACH_DAYS = 370;
/** How far before its first fill an entry's decision is looked for. */
const ENTRY_REACH_DAYS = 10;

/** A date `days` after an ISO date, as an ISO date; the input back when it isn't a date. */
export function addDays(iso: string, days: number): string {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return iso;
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/** A view's rows across its pages. A failure after the first page keeps what was read. */
export type ViewRead = {
  rows: SlotRow[];
  /** The page that failed after the first, if one did. */
  error: unknown;
  /** The last session read. */
  lastRead: string | null;
  lastSession: string | null;
  failure: { session?: string; error?: string } | null;
  unreadable: RunFactsUnreadable[];
};

async function readView(run: string, view: RunFactsView, ticker: string, from: string, to: string | null): Promise<ViewRead> {
  const read: ViewRead = { rows: [], error: null, lastRead: null, lastSession: null, failure: null, unreadable: [] };
  let cursor: string | undefined;
  let first = true;
  for (;;) {
    let page: RunFacts;
    try {
      page = await fetchRunFacts({ run, view, from, ...(to ? { to } : {}), tickers: [ticker], cursor });
    } catch (error) {
      if (first) throw error;
      read.error = error;
      return read;
    }
    first = false;
    read.rows.push(...(page.rows as SlotRow[]));
    read.lastRead = page.to ?? read.rows[read.rows.length - 1]?.session ?? read.lastRead;
    read.lastSession = page.last_session;
    read.failure = (page.failure as ViewRead["failure"]) ?? read.failure;
    read.unreadable.push(...(page.unreadable ?? []));
    if (!page.next_cursor) return read;
    cursor = page.next_cursor;
  }
}

export type TradeDecisionsRead = {
  start: string;
  entry: string;
  rows: DecisionRows;
  /** The first later page that failed, and the last session every view was read to. */
  partial: { error: unknown; lastRead: string } | null;
  lastSession: string | null;
  failure: { session?: string; error?: string } | null;
  unreadable: RunFactsUnreadable[];
};

/**
 * Reads the trade's decisions in two steps: the entry and the signal behind it (Execution around
 * the first fill, Alpha up to a year before), then all five slots from that signal to the last
 * fill, or to the run's end for a position still open.
 */
export async function readTradeDecisions(run: string, ticker: string, firstFill: string, end: string | null): Promise<TradeDecisionsRead> {
  const [execution, alpha] = await Promise.all([
    readView(run, "execution", ticker, addDays(firstFill, -ENTRY_REACH_DAYS), firstFill),
    readView(run, "alpha", ticker, addDays(firstFill, -SIGNAL_REACH_DAYS), firstFill),
  ]);
  // A later page that failed here could hide the entry or its signal: read again rather than
  // start the list from an older one.
  const broke = execution.error ?? alpha.error;
  if (broke != null) throw broke;
  const entry = findEntry(execution.rows, ticker, firstFill);
  const start = entry
    ? startSession(alpha.rows, ticker, entry)
    : (sessionBefore(execution.rows, firstFill) ?? firstFill);
  // The Universe row before the start tells whether the ticker entered on it.
  const from = addDays(start, -ENTRY_REACH_DAYS);
  const reads = await Promise.all(DECISION_SLOTS.map((view) => readView(run, view, ticker, from, end)));
  const rows = Object.fromEntries(DECISION_SLOTS.map((slot, i) => [slot, reads[i]!.rows])) as DecisionRows;
  const broken = reads.filter((r) => r.error != null);
  const partial = broken.length
    ? { error: broken[0]!.error, lastRead: broken.map((r) => r.lastRead ?? start).sort()[0]! }
    : null;
  const unreadable = new Map<string, RunFactsUnreadable>();
  for (const r of reads) for (const u of r.unreadable) unreadable.set(u.session ?? `line ${u.line}`, u);
  return {
    start,
    entry: entry?.session ?? firstFill,
    rows,
    partial,
    lastSession: reads.find((r) => r.lastSession)?.lastSession ?? null,
    failure: reads.find((r) => r.failure)?.failure ?? null,
    unreadable: [...unreadable.values()].filter((u) => u.session),
  };
}

/** The words a trade's entries borrow from the slot tabs: rule labels, action and field titles. */
export function useDecisionWords(): DecisionWords {
  const names = {
    universe: useRuleName("universe"),
    alpha: useRuleName("alpha"),
    portfolio: useRuleName("portfolio"),
    risk: useRuleName("risk"),
    execution: useRuleName("execution"),
  };
  const authoring = useAuthoring();
  const { universe, alpha, portfolio, risk, execution } = names;
  return useMemo(() => wordsFrom({ universe, alpha, portfolio, risk, execution }, authoring), [universe, alpha, portfolio, risk, execution, authoring]);
}

export function wordsFrom(names: Record<DecisionSlot, (id: string) => string>, authoring: V3Authoring | null | undefined): DecisionWords {
  return {
    rule: (slot, id) => names[slot](id),
    riskAction: (action) => describeAction(action, names.risk, authoring),
    valueRead: (path, value) => {
      const dot = path.indexOf(".");
      const ns = dot > 0 ? path.slice(0, dot) : "";
      const name = dot > 0 ? path.slice(dot + 1) : path;
      const field = authoring?.fields.find((f) => f.ns === ns && f.name === name);
      return { label: fieldName(authoring, ns, name).text, value: valueWords(value, field?.unit) };
    },
  };
}

/** An error's reason inside a sentence: no leading capital, no closing full stop. */
function reasonOf(error: unknown): string {
  const text = errorText(error, SERVER_UNREADABLE).replace(/\.$/, "");
  return text.charAt(0).toLowerCase() + text.slice(1);
}

const NO_RECORD = /no version 3 session record/i;

function range(first: string, last: string, count: number): string {
  return count > 1 ? `${formatDate(first)} – ${formatDate(last)} · ${count} sessions` : formatDate(first);
}

/** A 44 px tap area below 1024 px wide, where the panel is tapped (designer review, #1212). */
const TAP = "max-lg:h-11 max-lg:min-w-11";
const box = "mt-2 rounded border border-dashed border-line px-2.5 py-3 text-[10px] text-ink-muted";
const note = "mt-2 rounded border border-line/70 bg-surface-raised px-2.5 py-2 text-[10px] text-ink-muted";

export type TradeDecisionsView =
  | { kind: "reading" }
  | { kind: "failed"; error: unknown }
  | { kind: "no_record" }
  | ({ kind: "read" } & TradeDecisionsRead);

/** The panel as drawn from a state; the hook below feeds it, stories feed it directly. */
export function TradeDecisionsPanel({
  ticker,
  end,
  view,
  strategyHash,
  onRetry,
  retrying = false,
}: {
  ticker: string;
  /** The last fill; null for a position still open at the run's end. */
  end: string | null;
  view: TradeDecisionsView;
  strategyHash?: string | null;
  onRetry: () => void;
  retrying?: boolean;
}) {
  const words = useDecisionWords();
  const namesStatus = useRuleNamesStatus();
  const [hintOpen, setHintOpen] = useState(false);
  const read = view.kind === "read" ? view : null;
  const entries = useMemo<DecisionEntry[]>(() => {
    if (!read) return [];
    const last = read.partial ? read.partial.lastRead : end;
    return decisionEntries(read.rows, { ticker, start: read.start, end: last, entry: read.entry }, words);
  }, [read, ticker, end, words]);
  const usesRuleIds = entries.length > 0 && (namesStatus === "changed" || namesStatus === "unreadable");
  const lastDay = end ?? read?.lastSession ?? null;

  return (
    <section className="border-b border-line bg-surface px-3 py-3 sm:px-4" aria-label="Strategy decision timeline" data-testid="trade-decisions">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="flex items-center gap-1.5 text-xs font-semibold text-ink">
          Strategy decisions
          {read ? (
            <button
              type="button"
              className={`inline-flex shrink-0 items-center justify-center text-ink-muted hover:text-ink lg:h-4 lg:w-4 max-lg:-my-3.5 max-lg:-ml-3 ${TAP}`}
              aria-label="About this list"
              aria-expanded={hintOpen}
              onClick={() => setHintOpen((open) => !open)}
            >
              <span aria-hidden className="inline-flex h-4 w-4 items-center justify-center rounded-full border border-line text-[9px] font-semibold">?</span>
            </button>
          ) : null}
        </h2>
        <div className="flex flex-wrap items-center gap-1.5 text-[9px] text-ink-muted">
          <span>Recorded backtest decisions</span>
          {strategyHash ? <IdBadge kind="version" id={strategyHash} /> : <span>version not recorded</span>}
        </div>
      </div>
      {hintOpen ? <p className="mt-1 text-[10px] text-ink-muted">Sessions where nothing changed for {ticker} are left out.</p> : null}

      {view.kind === "reading" ? (
        <p className={box} role="status">Reading the run's decisions for {ticker}…</p>
      ) : view.kind === "no_record" ? (
        <p className={box}>This run has no decision record, so its decisions can't be shown here.</p>
      ) : view.kind === "failed" ? (
        <div className={box} role="alert">
          <p>Couldn't read this run's decisions for {ticker}: {reasonOf(view.error)}. Try again; the trade's prices and fills above are not affected.</p>
          <Button type="button" variant="outline" size="sm" className={`mt-2 h-7 px-2 text-[10px] ${TAP}`} onClick={onRetry} disabled={retrying}>Retry</Button>
        </div>
      ) : (
        <>
          {view.partial ? (
            <div className={note} role="alert">
              <p>Showing decisions up to {formatDate(view.partial.lastRead)}. The rest couldn't be read: {reasonOf(view.partial.error)}.</p>
              <Button type="button" variant="outline" size="sm" className={`mt-2 h-7 px-2 text-[10px] ${TAP}`} onClick={onRetry} disabled={retrying}>Retry</Button>
            </div>
          ) : null}
          {view.failure?.session && view.lastSession && (end == null || view.lastSession < end) ? (
            <p className={note}>
              The run stopped with an error on {formatDate(view.failure.session)}, so its record holds no decisions for {ticker} after {formatDate(view.lastSession)}.
            </p>
          ) : null}
          {view.unreadable.length ? (
            <p className={note}>
              {plural(view.unreadable.length, "session")} in these dates are left out because their record couldn't be read: {view.unreadable.map((u) => formatDate(u.session!)).join(", ")}.
            </p>
          ) : null}
          {usesRuleIds ? (
            <p className={note}>
              {namesStatus === "changed"
                ? "Rules are shown by their ids because the strategy has changed since this run."
                : "Rules are shown by their ids because the strategy version this run used can't be read."}
            </p>
          ) : null}
          {entries.length ? (
            <ol className="mt-2 space-y-2">
              {entries.map((entry, index) => (
                <li
                  key={`${entry.slot}-${entry.first}-${index}`}
                  data-testid="trade-decision"
                  className="grid min-w-0 grid-cols-[5.5rem_minmax(0,1fr)] gap-x-3 rounded border border-line/70 px-2.5 py-2 text-[10px] sm:grid-cols-[6.5rem_minmax(0,1fr)]"
                >
                  <div>
                    <div className="font-semibold text-ink">{SLOT_LABELS[entry.slot]}</div>
                    <time className="text-[9px] text-ink-muted" dateTime={entry.first}>{range(entry.first, entry.last, entry.count)}</time>
                  </div>
                  <div className="min-w-0">
                    <div className="font-semibold text-ink">{entry.sentence}</div>
                    {entry.reason ? <p className="mt-0.5 break-words text-ink-muted">{entry.reason}</p> : null}
                    {entry.values.length ? (
                      <p className="mt-0.5 break-words text-ink-muted">{entry.values.map((v) => `${v.label}: ${v.value}`).join(" · ")}</p>
                    ) : null}
                  </div>
                </li>
              ))}
            </ol>
          ) : (
            <p className={box}>
              The run's record holds no decisions for {ticker} from {formatDate(view.start)} to {formatDate(view.partial?.lastRead ?? lastDay ?? view.start)}.
            </p>
          )}
        </>
      )}
    </section>
  );
}

/** The trade window's decisions for a version 3 run. Waits for the trade's first fill. */
export function TradeDecisions({
  runId,
  ticker,
  firstFill,
  end,
  strategyHash,
}: {
  runId: string;
  ticker: string;
  /** The trade's first fill date; null while the fills are read. */
  firstFill: string | null;
  end: string | null;
  strategyHash?: string | null;
}) {
  const query = useQuery({
    queryKey: ["trade-decisions", runId, ticker, firstFill, end],
    queryFn: () => readTradeDecisions(runId, ticker, firstFill!, end),
    enabled: Boolean(runId && ticker && firstFill),
    staleTime: 300_000,
    retry: false,
  });
  const { refetch } = query;
  const retry = useCallback(() => void refetch(), [refetch]);
  const view: TradeDecisionsView = query.data
    ? { kind: "read", ...query.data }
    : query.isError
      ? NO_RECORD.test(query.error instanceof Error ? query.error.message : "")
        ? { kind: "no_record" }
        : { kind: "failed", error: query.error }
      : { kind: "reading" };
  return <TradeDecisionsPanel ticker={ticker} end={end} view={view} strategyHash={strategyHash} onRetry={retry} retrying={query.isFetching} />;
}
