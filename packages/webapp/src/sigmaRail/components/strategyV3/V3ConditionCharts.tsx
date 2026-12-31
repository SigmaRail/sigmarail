import { keepPreviousData, QueryClient, QueryClientContext, useQuery } from "@tanstack/react-query";
import { createContext, useContext, useMemo, useState, type ReactNode } from "react";
import { AS_OF_RANGE_QUERY } from "../../lib/asOfRangeQuery";
import { useDebouncedValue } from "../../lib/useDebouncedValue";
import { ConditionCountsRefused, fetchConditionCounts, type ConditionCounts, type ConditionCountsLine } from "../../api/conditionCounts";
import { formatDate, formatNumber } from "../../lib/format";
import { RANGE_PRESETS, clampWindow, presetWindow } from "../../lib/rangePresets";
import { TryAgainButton } from "../TryAgainButton";
import { cn } from "../../lib/utils";
import { PROBLEM_LOOK } from "../ruleFieldPicker/FieldNotice";
import { hasEmptySortKey, isLookBack, placeShows } from "./LookBackProblems";
import { V3ConditionChart, type ConditionChartState, type ConditionSeries } from "./V3ConditionChart";
import { useQueryCheck } from "./V3UniverseFunnel";
import type { V3Diagnostic, V3Expr, V3Query } from "./v3Document";

const NO_PROBLEMS: V3Diagnostic[] = [];

/*
 * The condition charts' page side (#1143, ADR 0114): the period, the request, the shared hover
 * line and the period line above the rows. Universe and the Screener compose this around the
 * condition list, which only places what `conditionChart` returns under each sentence (reuse
 * criterion, #1142). The date's counts never wait for the charts: they are separate requests.
 */

/** The charts' period: first and last session, ISO dates. */
export type ChartPeriod = { start: string; end: string };

/** Where the period comes from, said on Universe: the last backtest, or a new backtest's default. */
export type ChartPeriodSource = "backtest" | "default" | null;

/** The charts' state, as the period line says it. */
export type ChartsStatus =
  | { kind: "ready" }
  | { kind: "counting"; sessions: number | null }
  | { kind: "refused"; code: string }
  | { kind: "failed" }
  /** The charts can't load until a problem with the query is fixed; `message` says which (#1385, #1409). */
  | { kind: "waits"; message: string }
  /** The query doesn't check: no request; the diagnostics already say why. */
  | { kind: "unchecked" };

/** Sessions in a new backtest's default period (BacktestRunSetupDialog). */
export const DEFAULT_SESSIONS = 252;

/**
 * The `sessions` sessions ending on `end` (or the latest before it), from the loaded session list,
 * newest first; null until the list is known.
 */
export function sessionsEndingOn(datesDesc: string[] | undefined, end: string, sessions = DEFAULT_SESSIONS): ChartPeriod | null {
  if (!datesDesc?.length || !end) return null;
  let i = datesDesc.findIndex((d) => d <= end);
  if (i < 0) i = datesDesc.length - 1;
  const start = datesDesc[Math.min(datesDesc.length - 1, i + sessions - 1)]!;
  return { start, end: datesDesc[i]! };
}

/** Sessions of the loaded list inside `period`, or null when the list isn't known. */
export function sessionsIn(datesDesc: string[] | undefined, period: ChartPeriod): number | null {
  if (!datesDesc?.length) return null;
  return datesDesc.filter((d) => d >= period.start && d <= period.end).length;
}

const day = (iso: string) => formatDate(iso);

/** "11 Dec 2025 – 10 Dec 2026". */
export function periodText(period: ChartPeriod): string {
  return `${day(period.start)} – ${day(period.end)}`;
}

/** The period line's sentence for a status other than ready, in the words agreed on #1143. */
export function chartsMessage(status: ChartsStatus): string | null {
  if (status.kind === "counting") {
    return status.sessions != null ? `Counting ${formatNumber(status.sessions)} sessions…` : "Counting…";
  }
  if (status.kind === "failed") return "Couldn't load the charts.";
  if (status.kind === "waits") return status.message;
  if (status.kind === "refused" && status.code === "query_time_limit") {
    // The period is already on the line; "Choose a shorter period" is the button (#1143 story review).
    return "Too long to count within the time limit.";
  }
  if (status.kind === "refused" && status.code === "query_memory_limit") {
    return "These conditions need more memory than one count may use.";
  }
  return null;
}

const SOURCE: Record<Exclude<ChartPeriodSource, null>, string> = {
  backtest: "the last backtest's period",
  default: "the period a new backtest starts with",
};

// At least 44 px tall below 1024 px wide, where it is tapped (#1143 story review).
const linkButton =
  "rounded text-accent hover:underline focus:outline-none focus-visible:ring-1 focus-visible:ring-accent max-lg:inline-flex max-lg:h-11 max-lg:items-center";

/**
 * "Charts: 11 Dec 2025 – 10 Dec 2026, the period a new backtest starts with ▾", after "counts
 * for …" on the line above the rows. The period opens the picker (1M … Max, from and to); the
 * counting, refusal and failure messages sit here once, not on each row.
 */
export function ChartPeriodLine({
  period,
  source,
  date,
  status,
  onChange,
  onRetry,
  floor,
}: {
  period: ChartPeriod;
  source: ChartPeriodSource;
  /** The page's date. */
  date: string;
  status: ChartsStatus;
  onChange: (period: ChartPeriod) => void;
  onRetry: () => void;
  /** The earliest session there is, for Max. */
  floor?: string;
}) {
  const [open, setOpen] = useState(false);
  const message = chartsMessage(status);
  const outside = date && (date < period.start || date > period.end);
  const choose = (from: string, to: string) => {
    const w = clampWindow(from, to);
    onChange({ start: w.from, end: w.to });
  };
  return (
    <>
      <span data-testid="condition-charts-period" className="relative">
        <button
          type="button"
          data-learn-pass=""
          aria-haspopup="dialog"
          aria-expanded={open}
          data-testid="condition-charts-period-button"
          className="rounded hover:text-ink hover:underline focus:outline-none focus-visible:ring-1 focus-visible:ring-accent"
          onClick={() => setOpen((o) => !o)}
        >
          Charts: {periodText(period)}
          {source ? `, ${SOURCE[source]}` : ""} <span aria-hidden="true">▾</span>
        </button>
        {outside ? <span> · {day(date)} is outside this period</span> : null}
        {message && status.kind !== "waits" ? (
          <span data-testid="condition-charts-message" className={status.kind === "counting" ? "text-ink-faint" : "text-warn"}>
            {" · "}
            {message}{" "}
            {status.kind === "refused" ? (
              <button type="button" data-learn-pass="" className={linkButton} onClick={() => setOpen(true)}>
                Choose a shorter period
              </button>
            ) : status.kind === "failed" ? (
              <TryAgainButton inText data-learn-pass="" className={linkButton} onClick={onRetry} />
            ) : null}
          </span>
        ) : null}
        {open ? (
          <span
            role="dialog"
            aria-label="Charts period"
            data-testid="condition-charts-period-picker"
            className="absolute left-0 top-full z-30 mt-1 flex max-w-[calc(100vw-2rem)] flex-wrap items-center gap-1.5 rounded border border-line bg-surface p-2 shadow-md"
            onKeyDown={(event) => {
              if (event.key === "Escape") setOpen(false);
            }}
          >
            {RANGE_PRESETS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                data-learn-pass=""
                className="h-7 rounded border border-line px-1.5 text-[11px] text-ink-muted hover:bg-surface-raised hover:text-ink"
                onClick={() => {
                  const w = presetWindow(preset.id, period.end, preset.id === "MAX" ? floor : undefined);
                  if (w) choose(w.from, w.to);
                  setOpen(false);
                }}
              >
                {preset.label}
              </button>
            ))}
            <label className="inline-flex items-center gap-1">
              from
              <input
                type="date"
                aria-label="Charts from"
                className="rounded border border-line bg-background px-1 py-0.5 font-mono text-[11px] text-ink"
                value={period.start}
                max={period.end}
                onChange={(event) => event.target.value && choose(event.target.value, period.end)}
              />
            </label>
            <label className="inline-flex items-center gap-1">
              to
              <input
                type="date"
                aria-label="Charts to"
                className="rounded border border-line bg-background px-1 py-0.5 font-mono text-[11px] text-ink"
                value={period.end}
                min={period.start}
                onChange={(event) => event.target.value && choose(period.start, event.target.value)}
              />
            </label>
          </span>
        ) : null}
      </span>
      {status.kind === "waits" ? (
        // Below the line, clear of the period picker, which opens under the button.
        <span data-testid="condition-charts-message" className={cn("mt-1 block", PROBLEM_LOOK)}>
          {status.message}
        </span>
      ) : null}
    </>
  );
}

/** A count answered for a query: the counts and the query they were counted for. */
export type AnsweredCounts = { query: V3Query; counts: ConditionCounts };

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/**
 * The line counted for the condition at `path` (under `queryPath`): the answered line at that
 * path while it holds the same expression, else the answered line holding that expression (a moved
 * condition), else null (a new one).
 */
export function lineFor(answer: AnsweredCounts, queryPath: string, path: string, condition: V3Expr): ConditionCountsLine | null {
  const lines = answer.counts.series.lines;
  const rel = path.startsWith(`${queryPath}.`) ? path.slice(queryPath.length + 1) : path;
  const where = answer.query.where;
  const items = where?.type === "all" && Array.isArray(where.items) ? (where.items as V3Expr[]) : null;
  const at = (r: string): V3Expr | null | undefined => {
    if (r === "where") return where;
    const m = /^where\.items\[(\d+)\]$/.exec(r);
    return m && items ? items[Number(m[1])] : undefined;
  };
  const direct = lines.find((l) => l.path === rel);
  if (direct && same(at(rel), condition)) return direct;
  if (items) {
    const j = items.findIndex((it) => same(it, condition));
    if (j >= 0) return lines.find((l) => l.path === `where.items[${j}]`) ?? null;
  }
  if (!items && same(where, condition)) return lines.find((l) => l.path === "where") ?? null;
  return null;
}

/**
 * The `conditionChart` slot for the condition list: each condition's chart from `answer`, one
 * hover line shared by every row, the readout on the hovered row.
 */
export function useConditionChartSlot({
  queryPath,
  answer,
  stale,
  status,
  date,
  onPick,
  initialHover = null,
}: {
  /** A hovered point and row to open with (the story's readout). */
  initialHover?: { point: number; path: string; touched?: boolean } | null;
  queryPath: string;
  answer: AnsweredCounts | null;
  /** `answer` was counted for another query or period than the one on screen. */
  stale: boolean;
  status: ChartsStatus;
  date: string;
  onPick: (date: string) => void;
}): (path: string, condition: V3Expr) => ReactNode {
  const [hover, setHover] = useState<{ point: number; path: string } | null>(initialHover);
  return (path, condition) => {
    const line = answer ? lineFor(answer, queryPath, path, condition) : null;
    let state: ConditionChartState;
    if (status.kind !== "ready" && status.kind !== "counting") state = "empty";
    else if (!line) state = status.kind === "counting" ? "counting" : "empty";
    else state = stale ? "stale" : "ready";
    const series: ConditionSeries | null = line ? { left: line.left, alone: line.alone, unknown: line.unknown } : null;
    const n = /\[(\d+)\]$/.exec(path);
    return (
      <V3ConditionChart
        label={n ? `Condition ${Number(n[1]) + 1}` : "Condition 1"}
        state={state}
        points={answer?.counts.series ?? null}
        series={series}
        date={date}
        hovered={hover?.point ?? null}
        readout={hover?.path === path}
        initialTouched={Boolean(initialHover?.touched && initialHover.path === path)}
        onHover={(point, here) => setHover(point == null ? null : { point, path: here ? path : (hover?.path ?? path) })}
        onPick={(picked) => {
          setHover(null);
          onPick(picked);
        }}
      />
    );
  };
}

/**
 * The charts of a query over `period`: one request per query, params and period; the last answer
 * stays, dimmed, while an edit is counted (#1143 point 13).
 */
/** Never fetches: stands in where no query client is provided. */
const INERT_CLIENT = new QueryClient();

export function useConditionCounts({
  query,
  params,
  defs,
  period,
  enabled,
}: {
  query: V3Query | null;
  params?: Record<string, unknown> | null;
  /** The document's definitions, sent unchanged so the reader inlines them as the preview does. */
  defs?: Record<string, unknown> | null;
  period: ChartPeriod | null;
  enabled: boolean;
}) {
  // An editor shown with no query client (a test, a story without one) charts nothing.
  const own = useContext(QueryClientContext);
  const result = useQuery(
    {
      queryKey: ["sigmarail-condition-counts", query, params ?? null, defs ?? null, period],
      queryFn: async ({ signal }): Promise<AnsweredCounts> => ({
        query: query!,
        counts: await fetchConditionCounts(query, period!, { params, defs, bucket: "session", signal }),
      }),
      enabled: Boolean(own) && enabled && Boolean(query && period),
      placeholderData: keepPreviousData,
      retry: false,
      staleTime: 5 * 60_000,
    },
    own ?? INERT_CLIENT,
  );
  let status: ChartsStatus;
  if (!enabled) status = { kind: "unchecked" };
  else if (result.isFetching) status = { kind: "counting", sessions: null };
  else if (result.error instanceof ConditionCountsRefused) {
    status = result.error.code === "invalid_universe_query" ? { kind: "unchecked" } : { kind: "refused", code: result.error.code };
  } else if (result.error) status = { kind: "failed" };
  else status = { kind: "ready" };
  const answer = result.error ? null : (result.data ?? null);
  // This request's own failure: none while it is off or running.
  const error = enabled && !result.isFetching ? (result.error ?? null) : null;
  return { answer, stale: result.isPlaceholderData, status, error, retry: () => void result.refetch() };
}

/** The page's one charts period, shared by the condition charts and Membership history (#1143). */
export type ConditionPeriod = {
  period: ChartPeriod | null;
  /** Where it comes from, said on Universe; null on the Screener or once chosen. */
  source: ChartPeriodSource;
  choose: (period: ChartPeriod) => void;
  /** The loaded sessions, newest first. */
  datesDesc: string[] | undefined;
};

const PeriodContext = createContext<ConditionPeriod | null>(null);

/** The charts period of the page around, or null outside one. */
export function useConditionPeriod(): ConditionPeriod | null {
  return useContext(PeriodContext);
}

/**
 * The page's charts period (#1143 decision 1): the last backtest's on Universe, else the latest
 * `DEFAULT_SESSIONS` sessions (a new backtest's default); on the Screener, `DEFAULT_SESSIONS`
 * ending on the page's date. A chosen period replaces it: kept by the page when it passes
 * `chosen` and `onChoose` (the Screener's address), else here until the default changes.
 */
export function ConditionPeriodProvider({
  backtestPeriod = null,
  defaultEnd,
  source,
  chosen,
  onChoose,
  pending = false,
  children,
}: {
  /** The page's own period is still loading (the last backtest): nothing is counted yet. */
  pending?: boolean;
  backtestPeriod?: ChartPeriod | null;
  /** Where the default period ends; the latest session when absent. */
  defaultEnd?: string | null;
  /** Say where the period comes from (Universe). */
  source: boolean;
  chosen?: ChartPeriod | null;
  onChoose?: (period: ChartPeriod) => void;
  children: ReactNode;
}) {
  const datesQuery = useQuery({ ...AS_OF_RANGE_QUERY });
  const datesDesc = datesQuery.data;
  const fallback = backtestPeriod ?? sessionsEndingOn(datesDesc, defaultEnd || datesDesc?.[0] || "");
  const fallbackKey = fallback ? `${fallback.start}..${fallback.end}` : "";
  const [local, setLocal] = useState<{ on: string; period: ChartPeriod } | null>(null);
  const controlled = onChoose !== undefined;
  const picked = controlled ? (chosen ?? null) : local && local.on === fallbackKey ? local.period : null;
  const value = useMemo<ConditionPeriod>(
    () => ({
      period: pending ? null : (picked ?? fallback),
      source: !source || picked ? null : backtestPeriod ? "backtest" : "default",
      choose: (next) => (controlled ? onChoose!(next) : setLocal({ on: fallbackKey, period: next })),
      datesDesc,
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [pending, picked?.start, picked?.end, fallbackKey, source, backtestPeriod, controlled, onChoose, datesDesc],
  );
  return <PeriodContext.Provider value={value}>{children}</PeriodContext.Provider>;
}

/**
 * Everything a page passes the query editor for the charts (#1143): the `conditionChart` slot and
 * the period line, over the period of the `ConditionPeriodProvider` around it.
 */
export function useConditionCharts({
  query,
  params,
  defs,
  enabled,
  date,
  onPickDate,
  queryPath,
  problems = NO_PROBLEMS,
}: {
  query: V3Query | null;
  params?: Record<string, unknown> | null;
  /** The document's `defs`, unchanged. */
  defs?: Record<string, unknown> | null;
  /** The page has a query to chart: false sends no request. */
  enabled: boolean;
  /** The page's date. */
  date: string;
  onPickDate: (date: string) => void;
  queryPath: string;
  /**
   * The problems Check reports under the query on screen. One that isn't a look-back problem sends
   * no request: the problems already say why (#1409).
   */
  problems?: V3Diagnostic[];
}) {
  const check = useQueryCheck();
  const shared = useConditionPeriod();
  const period = shared?.period ?? null;
  const datesDesc = shared?.datesDesc;
  // An edit is counted once typing settles, as the results are (500 ms); meanwhile the last
  // charts stay, dimmed.
  const liveKey = JSON.stringify({ query, params: params ?? null, defs: defs ?? null });
  const settledKey = useDebouncedValue(liveKey, 500);
  const settled = useMemo(
    () => JSON.parse(settledKey) as { query: V3Query | null; params: Record<string, unknown> | null; defs: Record<string, unknown> | null },
    [settledKey],
  );
  const asks = enabled && problems.every(isLookBack) && !hasEmptySortKey(query);
  const counts = useConditionCounts({ ...settled, period, enabled: asks && settledKey === liveKey });
  const waiting = settledKey !== liveKey && asks;
  // Not asked because of another problem: a look-back problem in the filter would refuse the charts all the same.
  const unaskedLookBack = !asks && problems.some((p) => isLookBack(p) && p.path.startsWith(`${queryPath}.where`));
  const shows = placeShows("charts", { query, asked: !waiting, error: counts.error, check, unaskedLookBack });
  const counting = (): ChartsStatus => ({ kind: "counting", sessions: period ? sessionsIn(datesDesc, period) : null });
  let status: ChartsStatus;
  if (!enabled) status = counts.status;
  else if (shows.kind === "waits") status = shows;
  else if (!asks) status = counts.status;
  else if ((counts.status.kind === "counting" || waiting) && period) status = counting();
  else if (shows.kind === "loading") status = counting();
  else status = counts.status;
  const conditionChart = useConditionChartSlot({
    queryPath,
    answer: counts.answer,
    stale: counts.stale || waiting,
    status,
    date,
    onPick: onPickDate,
  });
  const chartPeriod =
    shared && period ? (
      <ChartPeriodLine
        period={period}
        source={shared.source}
        date={date}
        status={status}
        onChange={shared.choose}
        onRetry={counts.retry}
        floor={datesDesc?.[datesDesc.length - 1]}
      />
    ) : null;
  return { conditionChart, chartPeriod, period };
}

/** A document's declared parameter values, as the reader takes them. */
export function paramValues(params: Record<string, { value: unknown }> | undefined): Record<string, unknown> {
  return Object.fromEntries(Object.entries(params ?? {}).map(([name, p]) => [name, p.value]));
}
