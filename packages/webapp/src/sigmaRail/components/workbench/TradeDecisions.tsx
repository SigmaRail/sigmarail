/**
 * A version 3 trade in the trade window: why the run made it, from the run-facts `trade` view
 * (#1559, ADR 0147), and below it what each slot decided for the ticker session by session
 * (#1212, ADR 0061). The list is a record; only the `trade` view says why. The two are read, and
 * fail, separately.
 */

import { useEffect, useId, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@sb/webapp-core/components/ui/button";

import {
  fetchRunFacts,
  refusalCode,
  type RunFacts,
  type RunFactsUnreadable,
  type RunFactsView,
  type TradeFacts,
  type TradeRule,
  type TradeSummary,
} from "../../api/runFacts";
import { SERVER_UNREADABLE } from "../../api/httpErrors";
import { formatDate, plural } from "../../lib/format";
import type { TradeEntry, TradeEntryUnknown } from "../../lib/campaignFills";
import { fieldName } from "../../lib/servedTitle";
import { tradeEntryGapWords } from "../../lib/splitWords";
import { useAuthoring } from "../../lib/useAuthoring";
import { errorText } from "../RequestState";
import { IdBadge } from "../IdBadge";
import { describeAction } from "../runSlots/RunRiskTab";
import { useRuleName, useRuleNamesStatus } from "../runSlots/ruleNames";
import type { SlotRow } from "../runSlots/runSlotModel";
import type { V3Authoring } from "../strategyV3/v3Document";
import { TryAgainButton } from "../TryAgainButton";
import {
  DECISION_SLOTS,
  decisionEntries,
  sessionBefore,
  valueWords,
  type DecisionEntry,
  type DecisionRows,
  type DecisionSlot,
  type DecisionWords,
} from "./tradeDecisionEntries";
import { TradeExplanation } from "./TradeExplanation";

const SLOT_LABELS: Record<DecisionSlot, string> = {
  universe: "Universe",
  alpha: "Alpha",
  portfolio: "Portfolio",
  risk: "Risk",
  execution: "Execution",
};

/** How far before the list's start the slots are read, for the state it started from. */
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
  /** The list starts at the ticker's first fill: the decisions behind it are not known. */
  fromFirstFill: boolean;
  rows: DecisionRows;
  /** The first later page that failed, and the last session every view was read to. */
  partial: { error: unknown; lastRead: string } | null;
  lastSession: string | null;
  failure: { session?: string; error?: string } | null;
  unreadable: RunFactsUnreadable[];
};

/**
 * Where the list starts: the signal behind the ticker's first trade in the run, or the session
 * before the one that placed its opening order when the run records no signal for it.
 */
export type ListStart = { signal: string | null; decided: string };

/** The list's start from the first trade's own answer; null when it holds no trade. */
export function listStartOf(facts: TradeFacts | undefined): ListStart | null {
  if (!facts?.trade) return null;
  const alpha = facts.rows.find((row) => row.step === "alpha");
  const portfolio = facts.rows.find((row) => row.step === "portfolio");
  const signal = alpha?.session ?? null;
  const decided = portfolio?.session ?? signal;
  return decided ? { signal, decided } : null;
}

/** Reads all five slots from the list's start to the last fill, or to the run's end for a position still open. */
export async function readTradeDecisions(
  run: string,
  ticker: string,
  firstFill: string,
  begins: ListStart | null,
  end: string | null,
): Promise<TradeDecisionsRead> {
  // The Universe row before the start tells whether the ticker entered on it.
  const from = addDays(begins ? (begins.signal ?? begins.decided) : firstFill, -ENTRY_REACH_DAYS);
  const reads = await Promise.all(DECISION_SLOTS.map((view) => readView(run, view, ticker, from, end)));
  const rows = Object.fromEntries(DECISION_SLOTS.map((slot, i) => [slot, reads[i]!.rows])) as DecisionRows;
  const execution = reads[DECISION_SLOTS.indexOf("execution")]!.rows;
  const start = begins ? (begins.signal ?? sessionBefore(execution, begins.decided) ?? begins.decided) : firstFill;
  const broken = reads.filter((r) => r.error != null);
  const partial = broken.length
    ? { error: broken[0]!.error, lastRead: broken.map((r) => r.lastRead ?? start).sort()[0]! }
    : null;
  const unreadable = new Map<string, RunFactsUnreadable>();
  for (const r of reads) for (const u of r.unreadable) unreadable.set(u.session ?? `line ${u.line}`, u);
  return {
    start,
    entry: begins?.decided ?? firstFill,
    fromFirstFill: begins == null,
    rows,
    partial,
    lastSession: reads.find((r) => r.lastSession)?.lastSession ?? null,
    failure: reads.find((r) => r.failure)?.failure ?? null,
    unreadable: [...unreadable.values()].filter((u) => u.session),
  };
}

type RuleNames = Record<DecisionSlot, (id: string) => string>;

function useRuleNames(): RuleNames {
  const universe = useRuleName("universe");
  const alpha = useRuleName("alpha");
  const portfolio = useRuleName("portfolio");
  const risk = useRuleName("risk");
  const execution = useRuleName("execution");
  return useMemo(() => ({ universe, alpha, portfolio, risk, execution }), [universe, alpha, portfolio, risk, execution]);
}

/** The labels the `trade` view gives its rules, by slot and ID; a rule it names by its ID has none. */
export function servedRuleLabels(...answers: Array<TradeFacts | null | undefined>): Map<string, string> {
  const labels = new Map<string, string>();
  const add = (rule: TradeRule | null | undefined) => {
    if (rule?.slot && rule.label !== rule.id) labels.set(`${rule.slot}.${rule.id}`, rule.label);
  };
  for (const row of answers.flatMap((answer) => answer?.rows ?? [])) {
    if (row.step === "orders") {
      for (const order of row.orders) [order.decided_by, order.rule, ...order.traced_rules].forEach(add);
    } else if (row.step === "stops") {
      row.changes.forEach((change) => add(change.rule));
    } else {
      row.rules.forEach(add);
      if (row.step !== "screen" && row.step !== "portfolio") add(row.rule);
    }
  }
  return labels;
}

/** The view's label for a rule it names, so one rule has one name on the page; else the run's own. */
function namesWith(names: RuleNames, labels: Map<string, string>, onId?: () => void): RuleNames {
  const name = (slot: DecisionSlot) => (id: string) => {
    const said = labels.get(`${slot}.${id}`) ?? names[slot](id);
    if (said === `rule ${id}`) onId?.();
    return said;
  };
  return Object.fromEntries(DECISION_SLOTS.map((slot) => [slot, name(slot)])) as RuleNames;
}

/** The words a trade's entries borrow from the slot tabs: rule labels, action and field titles. */
export function wordsFrom(names: RuleNames, authoring: V3Authoring | null | undefined): DecisionWords {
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

/** Why this trade: what the `trade` view answered for the opened row, or why there is no answer. */
export type ExplanationView =
  | { kind: "reading" }
  | { kind: "failed"; error: unknown }
  /** The server's own sentence: no such trade, no session record, or a paper run. */
  | { kind: "refused"; words: string }
  | ({ kind: "gap" } & TradeEntryUnknown)
  | { kind: "explained"; facts: TradeFacts & { trade: TradeSummary } };

/** Reads again the ticker's first trade, which says where the list starts. */
type StartRetry = { onRetry: () => void; retrying: boolean };

/** The rows of the list, with the notes its read needs. */
function DecisionList({
  ticker,
  end,
  view,
  labels,
  onRetry,
  retrying,
  startRetry,
}: {
  ticker: string;
  end: string | null;
  view: TradeDecisionsView;
  labels: Map<string, string>;
  onRetry: () => void;
  retrying: boolean;
  startRetry: StartRetry | null;
}) {
  const names = useRuleNames();
  const authoring = useAuthoring();
  const namesStatus = useRuleNamesStatus();
  const read = view.kind === "read" ? view : null;
  const { entries, showsAnId } = useMemo<{ entries: DecisionEntry[]; showsAnId: boolean }>(() => {
    if (!read) return { entries: [], showsAnId: false };
    let ids = false;
    const words = wordsFrom(namesWith(names, labels, () => (ids = true)), authoring);
    const last = read.partial ? read.partial.lastRead : end;
    const listed = decisionEntries(read.rows, { ticker, start: read.start, end: last, entry: read.entry }, words);
    return { entries: listed, showsAnId: ids };
  }, [read, ticker, end, names, labels, authoring]);
  const lastDay = end ?? read?.lastSession ?? null;

  if (view.kind === "reading") return <p className={box} role="status">Reading the run's decisions for {ticker}…</p>;
  if (view.kind === "no_record") return <p className={box}>This run has no decision record, so its decisions can't be shown here.</p>;
  if (view.kind === "failed") {
    return (
      <div className={box} role="alert">
        <p>Couldn't read this run's decisions for {ticker}: {reasonOf(view.error)}. Try again; the trade's prices and fills are not affected.</p>
        <TryAgainButton className={`mt-2 h-7 px-2 text-[10px] ${TAP}`} onClick={onRetry} retrying={retrying} />
      </div>
    );
  }
  return (
    <>
      {view.fromFirstFill ? (
        <div className={note}>
          <p>This list starts on {formatDate(view.start)}. Earlier decisions for {ticker}, such as the signal behind the entry, aren't shown.</p>
          {startRetry ? (
            <TryAgainButton className={`mt-2 h-7 px-2 text-[10px] ${TAP}`} onClick={startRetry.onRetry} retrying={startRetry.retrying} />
          ) : null}
        </div>
      ) : null}
      {view.partial ? (
        <div className={note} role="alert">
          <p>Showing decisions up to {formatDate(view.partial.lastRead)}. The rest couldn't be read: {reasonOf(view.partial.error)}.</p>
          <TryAgainButton className={`mt-2 h-7 px-2 text-[10px] ${TAP}`} onClick={onRetry} retrying={retrying} />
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
      {showsAnId && (namesStatus === "changed" || namesStatus === "unreadable") ? (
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
  );
}

/** Both parts as drawn from their states; the hook below feeds it, stories feed it directly. */
export function TradeDecisionsPanel({
  ticker,
  openedOn,
  end,
  explanation,
  onRetryExplanation,
  retryingExplanation = false,
  view,
  labels,
  strategyHash,
  onRetry,
  retrying = false,
  startRetry = null,
  listOpen,
  onListOpen,
}: {
  ticker: string;
  /** The day the opened row's own shares were bought. */
  openedOn: string;
  /** The last fill; null for a position still open at the run's end. */
  end: string | null;
  explanation: ExplanationView;
  onRetryExplanation: () => void;
  retryingExplanation?: boolean;
  /** The session list; null when the run has no session record, so there is no list. */
  view: TradeDecisionsView | null;
  /** The `trade` view's rule labels. */
  labels: Map<string, string>;
  strategyHash?: string | null;
  onRetry: () => void;
  retrying?: boolean;
  /** Set when the first trade couldn't be read, so the list starts later than it should. */
  startRetry?: StartRetry | null;
  listOpen: boolean;
  onListOpen: (open: boolean) => void;
}) {
  const names = useRuleNames();
  const authoring = useAuthoring();
  const words = useMemo(() => wordsFrom(namesWith(names, labels), authoring), [names, labels, authoring]);
  const [hintOpen, setHintOpen] = useState(false);
  const listId = useId();
  const read = view?.kind === "read" ? view : null;
  const lastDay = read ? (read.partial?.lastRead ?? end ?? read.lastSession ?? read.start) : null;

  return (
    <section className="border-b border-line bg-surface px-3 py-3 sm:px-4" aria-label="Why this trade" data-testid="trade-decisions">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-xs font-semibold text-heading">Why this trade</h2>
        <div className="flex flex-wrap items-center gap-1.5 text-[9px] text-ink-muted">
          <span>Recorded backtest decisions</span>
          {strategyHash ? <IdBadge kind="version" id={strategyHash} /> : <span>version not recorded</span>}
        </div>
      </div>

      {explanation.kind === "reading" ? (
        <p className={box} role="status">Reading why this trade was made…</p>
      ) : explanation.kind === "failed" ? (
        <div className={box} role="alert">
          <p>Couldn't read why this trade was made: {reasonOf(explanation.error)}. Try again; the trade's prices and fills are not affected.</p>
          <TryAgainButton className={`mt-2 h-7 px-2 text-[10px] ${TAP}`} onClick={onRetryExplanation} retrying={retryingExplanation} />
        </div>
      ) : explanation.kind === "refused" ? (
        <p className={box}>{explanation.words}</p>
      ) : explanation.kind === "gap" ? (
        <div className={box}>
          <p>{tradeEntryGapWords(explanation, ticker)}</p>
          {explanation.gap === "not_loaded" ? (
            <TryAgainButton className={`mt-2 h-7 px-2 text-[10px] ${TAP}`} onClick={onRetryExplanation} retrying={retryingExplanation} />
          ) : null}
        </div>
      ) : (
        <TradeExplanation facts={explanation.facts} openedOn={openedOn} words={words} />
      )}

      {view ? (
        <div className="mt-3" data-testid="trade-session-list">
          <div className="flex items-center gap-1.5">
            <h2 className="text-xs font-semibold text-heading">
              <button
                type="button"
                className="inline-flex items-center gap-1.5 text-left hover:underline max-lg:min-h-11"
                aria-expanded={listOpen}
                aria-controls={listId}
                onClick={() => onListOpen(!listOpen)}
              >
                <span aria-hidden className="text-[9px] text-ink-muted">{listOpen ? "▼" : "▶"}</span>
                {ticker}, session by session
              </button>
            </h2>
            {listOpen && read ? (
              <button
                type="button"
                className={`inline-flex shrink-0 items-center justify-center text-ink-muted hover:text-ink lg:h-4 lg:w-4 ${TAP}`}
                aria-label="About this list"
                aria-expanded={hintOpen}
                onClick={() => setHintOpen((open) => !open)}
              >
                <span aria-hidden className="inline-flex h-4 w-4 items-center justify-center rounded-full border border-line text-[9px] font-semibold">?</span>
              </button>
            ) : null}
          </div>
          <div id={listId}>
            {listOpen ? (
              <>
                {hintOpen && read ? (
                  <p className="mt-1 text-[10px] text-ink-muted">
                    This list covers {ticker} from {formatDate(read.start)} to {formatDate(lastDay)}, including any other trades in it between those dates. Sessions where nothing changed are left out.
                  </p>
                ) : null}
                <DecisionList ticker={ticker} end={end} view={view} labels={labels} onRetry={onRetry} retrying={retrying} startRetry={startRetry} />
              </>
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  );
}

/** The opened row's trade, as the modal finds it from the run's orders; null while they are read. */
export type TradeEntryRead = TradeEntry | null;

function useTradeFacts(runId: string, ticker: string, entrySession: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ["trade-facts", runId, ticker, entrySession],
    queryFn: () => fetchRunFacts({ run: runId, view: "trade", tickers: [ticker], entrySession: entrySession! }),
    enabled: Boolean(enabled && runId && ticker && entrySession),
    staleTime: 300_000,
    retry: false,
  });
}

/** The run has no session record: no trade to explain and no list to read. */
const withoutRecord = (facts: TradeFacts | undefined) =>
  Boolean(facts && !facts.trade && facts.reason && facts.source === "v3_sessions" && facts.sessions_total == null);

function explanationOf(entry: TradeEntryRead, facts: TradeFacts | undefined, error: unknown): ExplanationView {
  if (!entry) return { kind: "reading" };
  if ("gap" in entry) return { kind: "gap", ...entry };
  if (facts?.trade) return { kind: "explained", facts: { ...facts, trade: facts.trade } };
  if (facts) return { kind: "refused", words: facts.reason ?? "Not recorded" };
  if (!error) return { kind: "reading" };
  if (refusalCode(error) !== "not_found") return { kind: "failed", error };
  // The orders gave only the opening order's last fill, and the run's record says no trade opened
  // that day: the first buy's own day isn't in them.
  if (!entry.dayCertain) return { kind: "gap", gap: "no_first_buy" };
  return { kind: "refused", words: (error as Error).message };
}

/** The trade window's account of a version 3 trade. */
export function TradeDecisions({
  runId,
  ticker,
  openedOn,
  entry,
  onRetryOrders,
  retryingOrders = false,
  firstFill,
  end,
  strategyHash,
}: {
  runId: string;
  ticker: string;
  /** The day the opened row's own shares were bought. */
  openedOn: string;
  entry: TradeEntryRead;
  /** Asks again for the orders and splits the entry is found from. */
  onRetryOrders: () => void;
  retryingOrders?: boolean;
  /** The ticker's first fill in the run; null while the fills are read. */
  firstFill: string | null;
  end: string | null;
  strategyHash?: string | null;
}) {
  const entrySession = entry && !("gap" in entry) ? entry.session : null;
  const opened = useTradeFacts(runId, ticker, entrySession, true);
  const explanation = explanationOf(entry, opened.data, opened.error);

  // Open when there is no explanation to show, and then the person's to close.
  const [listOpen, setListOpen] = useState(false);
  const unexplained = explanation.kind !== "explained" && explanation.kind !== "reading";
  useEffect(() => {
    if (unexplained) setListOpen(true);
  }, [unexplained]);

  // The ticker's first trade says where the list starts; often it is the trade already read. When
  // it can't be read the list still shows, from the first fill, and says so.
  const first = useTradeFacts(runId, ticker, firstFill, listOpen);
  const begins = useMemo(() => listStartOf(first.data), [first.data]);
  const noRecord = withoutRecord(opened.data) ? opened.data : withoutRecord(first.data) ? first.data : null;
  const list = useQuery({
    queryKey: ["trade-decisions", runId, ticker, firstFill, begins, end],
    queryFn: () => readTradeDecisions(runId, ticker, firstFill!, begins, end),
    enabled: Boolean(listOpen && runId && ticker && firstFill && !noRecord && (first.data || first.isError)),
    staleTime: 300_000,
    retry: false,
  });
  const view: TradeDecisionsView = list.data
    ? { kind: "read", ...list.data }
    : list.isError
      ? NO_RECORD.test(list.error instanceof Error ? list.error.message : "")
        ? { kind: "no_record" }
        : { kind: "failed", error: list.error }
      : { kind: "reading" };
  // No such trade is an answer. When it is the trade explained above, that part has the Try again.
  const startUnread = !first.data && refusalCode(first.error) !== "not_found" && firstFill !== entrySession;
  const labels = useMemo(() => servedRuleLabels(first.data, opened.data), [first.data, opened.data]);

  return (
    <TradeDecisionsPanel
      ticker={ticker}
      openedOn={openedOn}
      end={end}
      explanation={noRecord ? { kind: "refused", words: noRecord.reason! } : explanation}
      onRetryExplanation={() => (explanation.kind === "gap" ? onRetryOrders() : void opened.refetch())}
      retryingExplanation={explanation.kind === "gap" ? retryingOrders : opened.isFetching}
      view={noRecord ? null : view}
      labels={labels}
      strategyHash={strategyHash}
      onRetry={() => void list.refetch()}
      retrying={list.isFetching}
      startRetry={startUnread ? { onRetry: () => void first.refetch(), retrying: first.isFetching } : null}
      listOpen={listOpen}
      onListOpen={setListOpen}
    />
  );
}
