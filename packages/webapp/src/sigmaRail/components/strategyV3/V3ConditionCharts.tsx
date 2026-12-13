import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { ConditionCountsRefused, fetchConditionCounts, type ConditionCounts, type ConditionCountsLine } from "../../api/conditionCounts";
import { formatDate, formatNumber } from "../../lib/format";
import { RANGE_PRESETS, clampWindow, presetWindow } from "../../lib/rangePresets";
import { V3ConditionChart, type ConditionChartState, type ConditionSeries } from "./V3ConditionChart";
import type { V3Expr, V3Query } from "./v3Document";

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
export function chartsMessage(status: ChartsStatus, period: ChartPeriod): string | null {
  if (status.kind === "counting") {
    return status.sessions != null ? `Counting ${formatNumber(status.sessions)} sessions…` : "Counting…";
  }
  if (status.kind === "failed") return "Couldn't load the charts.";
  if (status.kind === "refused" && status.code === "query_time_limit") {
    // Its last sentence, "Choose a shorter period.", is the button that opens the picker.
    return `These charts couldn't be counted within the time limit for ${periodText(period)}.`;
  }
  if (status.kind === "refused" && status.code === "query_memory_limit") {
    return "These conditions need more memory than one count may use. Try a period of under a year, or fewer conditions that look back over past sessions.";
  }
  return null;
}

const SOURCE: Record<Exclude<ChartPeriodSource, null>, string> = {
  backtest: "the last backtest's period",
  default: "the period a new backtest starts with",
};

const linkButton =
  "rounded text-accent hover:underline focus:outline-none focus-visible:ring-1 focus-visible:ring-accent";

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
  const message = chartsMessage(status, period);
  const outside = date && (date < period.start || date > period.end);
  const choose = (from: string, to: string) => {
    const w = clampWindow(from, to);
    onChange({ start: w.from, end: w.to });
  };
  return (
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
      {message ? (
        <span data-testid="condition-charts-message" className={status.kind === "counting" ? "text-ink-faint" : "text-warn"}>
          {" · "}
          {message}{" "}
          {status.kind === "refused" ? (
            <button type="button" data-learn-pass="" className={linkButton} onClick={() => setOpen(true)}>
              Choose a shorter period
            </button>
          ) : status.kind === "failed" ? (
            <button type="button" data-learn-pass="" className={linkButton} onClick={onRetry}>
              Retry
            </button>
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
  initialHover?: { point: number; path: string } | null;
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
    if (status.kind === "refused" || status.kind === "failed" || status.kind === "unchecked") state = "empty";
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
export function useConditionCounts({
  query,
  params,
  period,
  enabled,
}: {
  query: V3Query | null;
  params?: Record<string, unknown> | null;
  period: ChartPeriod | null;
  enabled: boolean;
}) {
  const result = useQuery({
    queryKey: ["sigmarail-condition-counts", query, params ?? null, period],
    queryFn: async ({ signal }): Promise<AnsweredCounts> => ({
      query: query!,
      counts: await fetchConditionCounts(query, period!, params, signal),
    }),
    enabled: enabled && Boolean(query && period),
    placeholderData: keepPreviousData,
    retry: false,
    staleTime: 5 * 60_000,
  });
  let status: ChartsStatus;
  if (!enabled) status = { kind: "unchecked" };
  else if (result.isFetching) status = { kind: "counting", sessions: null };
  else if (result.error instanceof ConditionCountsRefused) {
    status = result.error.code === "invalid_universe_query" ? { kind: "unchecked" } : { kind: "refused", code: result.error.code };
  } else if (result.error) status = { kind: "failed" };
  else status = { kind: "ready" };
  const answer = result.error ? null : (result.data ?? null);
  return { answer, stale: result.isPlaceholderData, status, retry: () => void result.refetch() };
}

/**
 * Everything a page passes the query editor for the charts (#1143): the `conditionChart` slot and
 * the period line. The period is the page's: the last backtest's on Universe, else the latest
 * `DEFAULT_SESSIONS` sessions (a new backtest's default); on the Screener, `DEFAULT_SESSIONS`
 * ending on the page's date. A chosen period replaces it until the page's own changes.
 */
export function useConditionCharts({
  query,
  params,
  enabled,
  date,
  onPickDate,
  backtestPeriod,
  defaultEnd,
  source,
  queryPath,
  datesDesc,
}: {
  query: V3Query | null;
  params?: Record<string, unknown> | null;
  /** The query checks: false sends no request. */
  enabled: boolean;
  /** The page's date. */
  date: string;
  onPickDate: (date: string) => void;
  /** Universe: the last backtest's period, or null for none. */
  backtestPeriod?: ChartPeriod | null;
  /** Where the default period ends: the latest session (Universe) or the page's date (Screener). */
  defaultEnd: string;
  /** Universe says where its period comes from; the Screener doesn't. */
  source: boolean;
  queryPath: string;
  /** The loaded sessions, newest first. */
  datesDesc: string[] | undefined;
}) {
  const fallback = backtestPeriod ?? sessionsEndingOn(datesDesc, defaultEnd);
  const fallbackKey = fallback ? `${fallback.start}..${fallback.end}` : "";
  const [chosen, setChosen] = useState<{ on: string; period: ChartPeriod } | null>(null);
  const period = chosen && chosen.on === fallbackKey ? chosen.period : fallback;
  const counts = useConditionCounts({ query, params, period, enabled });
  const status: ChartsStatus =
    counts.status.kind === "counting" && period ? { kind: "counting", sessions: sessionsIn(datesDesc, period) } : counts.status;
  const conditionChart = useConditionChartSlot({ queryPath, answer: counts.answer, stale: counts.stale, status, date, onPick: onPickDate });
  const chartPeriod = period ? (
    <ChartPeriodLine
      period={period}
      source={!source || (chosen && chosen.on === fallbackKey) ? null : backtestPeriod ? "backtest" : "default"}
      date={date}
      status={status}
      onChange={(next) => setChosen({ on: fallbackKey, period: next })}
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
