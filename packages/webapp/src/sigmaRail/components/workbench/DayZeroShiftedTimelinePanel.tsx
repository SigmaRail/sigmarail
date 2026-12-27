import {
  Table as WorkspaceTable,
  TableBody as WorkspaceTableBody,
  TableCell as WorkspaceTableCell,
  TableHead as WorkspaceTableHead,
  TableHeader as WorkspaceTableHeader,
  TableRow as WorkspaceTableRow,
} from "@sb/webapp-core/components/ui/table";
import { useId, useLayoutEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AS_OF_RANGE_QUERY } from "../../lib/asOfRangeQuery";
import { formatDate, formatMoney, formatPercent } from "../../lib/format";

/** A return held in percent units (1.23 means 1.23%), signed to one decimal with a true minus (#1003). */
export function pct(value: number | null | undefined): string {
  return formatPercent(value == null ? value : value / 100, { sign: "always" });
}
import { Button } from "@sb/webapp-core/components/ui/button";
import { runEquityQuery, runOrdersQuery } from "../../lib/runDetailQueries";
import { PanelState, panelStatus, type PanelStatus } from "../PanelState";

/** The size every label in the chart is drawn at, in pixels: one above the 10 px floor (#1485). */
const LABEL_PX = 11;
/** The width of one character of the chart's monospace labels, in pixels. */
const CHAR_PX = LABEL_PX * 0.6;
/**
 * A label that names a vertical line has a row of its own above the plot, so it never covers the
 * line, a point or another label: "First buy" in the first, the Day 10 mark in the second.
 */
const ROW_PX = 14;
const FIRST_ROW_Y = 11;
/** The room above the plot: the rows, then room for "Best" over a point on the plot's top edge. */
const TOP_PX = { oneRow: 38, twoRows: 52 };
/** Days closer together than this get no point of their own; the line alone shows them. */
const MIN_POINT_GAP_PX = 6;
/** The chart's size where nothing measures it (tests, the first paint). */
const UNMEASURED = { width: 740, height: 220 };

/**
 * The size the chart is drawn at, in pixels, so that one drawing unit is one pixel and a label
 * keeps its size whatever the chart's width (#1485). `ref` goes on the chart.
 */
function useDrawnSize() {
  const [chart, setChart] = useState<SVGSVGElement | null>(null);
  const [size, setSize] = useState(UNMEASURED);
  useLayoutEffect(() => {
    if (!chart) return;
    const take = (width: number, height: number) => {
      if (!(width > 0 && height > 0)) return;
      setSize((was) => (was.width === width && was.height === height ? was : { width, height }));
    };
    const box = chart.getBoundingClientRect();
    take(box.width, box.height);
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => take(entry?.contentRect.width ?? 0, entry?.contentRect.height ?? 0));
    observer.observe(chart);
    return () => observer.disconnect();
  }, [chart]);
  return { ref: setChart, size };
}

/** How many labels the return axis carries, 0 among them. */
const MIN_RETURN_TICKS = 5;
const MAX_RETURN_TICKS = 8;

/**
 * The return axis, in percent units, lowest first: evenly spaced labels on a round step that
 * reach the lowest and highest returns, five to eight of them, 0 always one (#1467). The step is
 * the smallest of 0.5, 1, 2, 5, 10, 20, 50… that needs no more than eight labels; half a percent
 * is the smallest because labels are written to one decimal. When that leaves fewer than five,
 * labels are added on the side where the line has less room. The chart's scale runs from the
 * first label to the last.
 */
export function returnTicks(lowPct: number, highPct: number): number[] {
  const low = Math.min(0, lowPct);
  const high = Math.max(0, highPct);
  // A return a rounding error past a step (0.6 * 100 = 60.00000000000001) is on that step.
  const reach = (step: number) => [Math.floor(low / step + 1e-9), Math.ceil(high / step - 1e-9)] as const;
  let step = 0.5;
  for (let size = 1; reach(step)[1] - reach(step)[0] + 1 > MAX_RETURN_TICKS; size *= 10) {
    step = [size, size * 2, size * 5].find((s) => reach(s)[1] - reach(s)[0] + 1 <= MAX_RETURN_TICKS) ?? size * 5;
  }
  let [first, last] = reach(step);
  while (last - first + 1 < MIN_RETURN_TICKS) {
    const roomAbove = last * step - high;
    const roomBelow = low - first * step;
    if (roomAbove < roomBelow || (roomAbove === roomBelow && last >= -first)) last += 1;
    else first -= 1;
  }
  const ticks: number[] = [];
  for (let i = first; i <= last; i += 1) ticks.push(i * step || 0);
  return ticks;
}

export interface ShiftedTimelineDay {
  dayIndex: number; // 0, 1, 2, ...
  date: string;
  dailyReturnPct: number;
  cumulativeReturnPct: number;
  equity: number;
  isPeak?: boolean;
  isInitial?: boolean;
}

function isWeekday(date: string): boolean {
  const day = new Date(`${date}T00:00:00Z`).getUTCDay();
  return day !== 0 && day !== 6;
}

/**
 * The dates of a run's equity curve that were trading sessions. The curve can carry flat
 * weekend and holiday points; counting those as days misnumbers the timeline (issue #444).
 * `sessions` is the screener's session calendar. It decides only the dates it covers; dates
 * outside it (a run newer than the screener's last load, or older than its first) and every
 * date while it is unknown fall back to dropping weekends, so no real session is lost.
 */
export function sessionDates(dates: string[], sessions?: Set<string> | null): string[] {
  if (!sessions || sessions.size === 0) return dates.filter(isWeekday);
  let first = "";
  let last = "";
  for (const d of sessions) {
    if (!first || d < first) first = d;
    if (!last || d > last) last = d;
  }
  return dates.filter((d) => (d >= first && d <= last ? sessions.has(d) : isWeekday(d)));
}

type FirstBuy = { kind: "bought"; at: number } | { kind: "none" } | { kind: "unknown" };
/** `unsure`: the order filled something before it was canceled or refused, but not how much is stored. */
type Fill = { buy: false } | { buy: true; at: number | null; unsure: boolean };

/** Why there is no timeline, once the run is known to have equity points. */
const NO_TIMELINE: Record<FirstBuy["kind"], string> = {
  none: "This run didn't buy anything, so there is no first buy to count from.",
  unknown:
    "Returns since the first buy can't be calculated because this run's orders don't show when it first bought, or whether it did.",
  bought:
    "Returns since the first buy can't be calculated because this run's equity on the day of its first buy isn't available.",
};
const NO_EQUITY =
  "Returns since the first buy can't be calculated because this run's equity history isn't available.";

/** The engine's own statuses and directions, as each source writes them: words in events, numbers in the stored result. */
const ORDER_FORMS = {
  order_events: {
    filled: ["filled", "partiallyFilled"],
    unfilled: ["new", "submitted", "canceled", "none", "invalid", "cancelPending", "updateSubmitted"],
    buy: "buy",
    notBuy: ["sell", "hold"],
    /** Epoch seconds. */
    fillTime: (o: Record<string, unknown>) => (typeof o.time === "number" && o.time > 0 ? o.time * 1000 : null),
    /** Each fill is its own event. */
    partlyFilled: () => false,
  },
  "backtest_results.orders": {
    filled: [3, 2],
    unfilled: [0, 1, 5, 6, 7, 8, 9],
    buy: 0,
    notBuy: [1, 2],
    /** ISO text, in UTC when it names no zone. `time` here is when the order was submitted, not filled. */
    fillTime: (o: Record<string, unknown>) => {
      if (typeof o.lastFillTime !== "string") return null;
      const zoned = /(Z|[+-]\d{2}:?\d{2})$/i.test(o.lastFillTime);
      const at = Date.parse(zoned ? o.lastFillTime : `${o.lastFillTime}Z`);
      return Number.isNaN(at) ? null : at;
    },
    /** One row per order, with its last status. The engine sets this time only on a fill, and stores no filled quantity. */
    partlyFilled: (o: Record<string, unknown>) => o.lastFillTime != null,
  },
};

/** Whether an order is a filled buy, and when; null when its status or direction can't be read. */
function readFill(raw: unknown, source: string | null | undefined): Fill | null {
  if (!raw || typeof raw !== "object") return null;
  if (source !== "order_events" && source !== "backtest_results.orders") return null;
  const order = raw as Record<string, unknown>;
  const form = ORDER_FORMS[source];
  const is = (known: readonly unknown[], value: unknown) => known.includes(value);
  const filled = is(form.filled, order.status);
  const buy = order.direction === form.buy;
  if ((!filled && !is(form.unfilled, order.status)) || (!buy && !is(form.notBuy, order.direction))) return null;
  if (!buy || (!filled && !form.partlyFilled(order))) return { buy: false };
  return { buy: true, at: form.fillTime(order), unsure: !filled };
}

/**
 * When a run first bought. "none" needs proof: an order count of exactly 0, or a whole list of
 * readable orders with no filled buy. The server also returns an empty list when it can't read
 * the stored orders, so an empty list alone proves nothing (#1460).
 */
function firstBuyOf(
  data: { source?: string | null; orders?: unknown[]; truncated?: boolean } | undefined,
  totalOrders: number | null | undefined,
): FirstBuy {
  const orders = data?.orders ?? [];
  const fills = orders.map((order) => readFill(order, data?.source));
  const times = fills.flatMap((fill) => (fill?.buy && !fill.unsure && fill.at !== null ? [fill.at] : []));
  if (times.length > 0) {
    // The stored result's list isn't in fill order, so a cut one may have dropped the first buy.
    if (data?.truncated && data.source === "backtest_results.orders") return { kind: "unknown" };
    const at = times.reduce((a, b) => Math.min(a, b));
    // An earlier buy we can't be sure of may be the first one.
    if (fills.some((fill) => fill?.buy && fill.unsure && (fill.at === null || fill.at < at))) return { kind: "unknown" };
    return { kind: "bought", at };
  }
  // A filled buy with no readable time, or one that filled an unknown amount.
  if (fills.some((fill) => fill?.buy)) return { kind: "unknown" };
  if (totalOrders === 0) return { kind: "none" };
  const allRead = orders.length > 0 && !data?.truncated && fills.every((fill) => fill !== null);
  return { kind: allRead ? "none" : "unknown" };
}

export function DayZeroShiftedTimelinePanel({
  runId,
  isV3 = false,
  totalOrders,
}: {
  runId: string;
  /** A version 3 run: count sessions and mark only the run's own events (issue #444). */
  isV3?: boolean;
  /** The report's own order count: 0 proves the run bought nothing; null or missing is unknown. */
  totalOrders: number | null | undefined;
}) {
  const [horizonDays, setHorizonDays] = useState<number>(30);
  const [hoverDay, setHoverDay] = useState<ShiftedTimelineDay | null>(null);
  const { ref: chartRef, size: drawn } = useDrawnSize();
  const titleId = useId();

  const equityQuery = useQuery({
    ...runEquityQuery(runId),
    enabled: Boolean(runId),
  });

  const sessionsQuery = useQuery({
    ...AS_OF_RANGE_QUERY,
    enabled: Boolean(runId) && isV3,
  });
  const sessions = useMemo(
    () => (sessionsQuery.data?.length ? new Set(sessionsQuery.data) : null),
    [sessionsQuery.data],
  );

  const ordersQuery = useQuery({
    ...runOrdersQuery(runId),
    enabled: Boolean(runId),
  });

  const firstBuy = useMemo(() => firstBuyOf(ordersQuery.data, totalOrders), [ordersQuery.data, totalOrders]);

  const timeline = useMemo(() => {
    const points = equityQuery.data?.points ?? [];
    if (points.length === 0 || firstBuy.kind !== "bought") return null;

    // 1. Aggregate points by calendar trading day (YYYY-MM-DD -> latest equity)
    const byDate = new Map<string, number>();
    for (const pt of points) {
      const ms = pt.t > 1e12 ? pt.t : pt.t * 1000;
      const dStr = new Date(ms).toISOString().slice(0, 10);
      byDate.set(dStr, pt.equity);
    }

    const allDates = Array.from(byDate.keys()).sort();
    // Schema 2 runs keep their calendar-day count (issue #444 leaves their panels as they are).
    const sortedDates = isV3 ? sessionDates(allDates, sessions) : allDates;
    // Day 0 is the first counted date on or after the first buy, never a dropped date.
    const buyDate = new Date(firstBuy.at).toISOString().slice(0, 10);
    const day0Idx = sortedDates.findIndex((d) => d >= buyDate);
    if (day0Idx < 0) return null;
    const day0DateStr = sortedDates[day0Idx];
    const baseEquity = byDate.get(day0DateStr)!;
    // A return needs a starting amount above zero.
    if (!(baseEquity > 0)) return null;

    // 2. Build shifted days from Day 0 onwards
    const days: ShiftedTimelineDay[] = [];
    const maxDays = Math.min(sortedDates.length - day0Idx, horizonDays + 1);

    let peakIdx = 0;
    let maxCum = -Infinity;

    for (let i = 0; i < maxDays; i++) {
      const dStr = sortedDates[day0Idx + i];
      const eq = byDate.get(dStr)!;
      const prevEq = i > 0 ? byDate.get(sortedDates[day0Idx + i - 1])! : baseEquity;

      const dailyReturnPct = ((eq - prevEq) / prevEq) * 100;
      const cumulativeReturnPct = ((eq - baseEquity) / baseEquity) * 100;

      if (cumulativeReturnPct > maxCum) {
        maxCum = cumulativeReturnPct;
        peakIdx = i;
      }

      days.push({
        dayIndex: i,
        date: dStr,
        dailyReturnPct,
        cumulativeReturnPct,
        equity: eq,
        isInitial: i === 0,
      });
    }

    if (days[peakIdx]) {
      days[peakIdx].isPeak = true;
    }

    // 3. Geometry calculations for Chart
    const svgW = drawn.width;
    const svgH = drawn.height;
    const cumVals = days.map((d) => d.cumulativeReturnPct);
    const ticks = returnTicks(Math.min(...cumVals), Math.max(...cumVals));
    // The left margin holds the longest return label and a gap.
    const tickChars = Math.max(...ticks.map((v) => pct(v).length));
    // A fixed 10-day time stop belongs to schema 2 presets; a version 3 run's exits come from its
    // own rules, so nothing is marked for it.
    const showTimeStop = !isV3 && days.length > 10;
    const pad = {
      top: showTimeStop ? TOP_PX.twoRows : TOP_PX.oneRow,
      right: 36,
      bottom: 32,
      left: Math.ceil(tickChars * CHAR_PX) + 10,
    };
    const innerW = svgW - pad.left - pad.right;
    const innerH = svgH - pad.top - pad.bottom;

    // A day number every 2 days (every 5 past 30 days), or fewer where the numbers would touch.
    const usualStep = days.length > 30 ? 5 : 2;
    const dayRoom = String(days.length - 1).length * CHAR_PX + 6;
    const perDay = innerW / Math.max(1, days.length - 1);
    const dayStep =
      [usualStep, 5, 10, 20, 50, 100].find((step) => step >= usualStep && step * perDay >= dayRoom) ?? days.length;
    /**
     * Where a centred label of `chars` characters goes so that none of it leaves the chart, or
     * goes left of `from`: the plot's left edge for a label among the return labels' heights.
     */
    const centred = (x: number, chars: number, from = 0) => {
      const half = (chars * CHAR_PX) / 2;
      return Math.max(Math.min(x, svgW - half), from + half);
    };

    const minVal = ticks[0]!;
    const maxVal = ticks[ticks.length - 1]!;

    const scaleX = (dIdx: number) =>
      pad.left + (dIdx / Math.max(1, days.length - 1)) * innerW;
    const scaleY = (v: number) =>
      pad.top + innerH - ((v - minVal) / (maxVal - minVal || 1)) * innerH;

    const linePoints = days.map((d) => `${scaleX(d.dayIndex)},${scaleY(d.cumulativeReturnPct)}`).join(" ");
    const areaPoints = `${scaleX(0)},${scaleY(0)} ` + linePoints + ` ${scaleX(days.length - 1)},${scaleY(0)}`;

    return {
      days,
      day0DateStr,
      baseEquity,
      peakDay: days[peakIdx],
      finalDay: days[days.length - 1],
      svgW,
      svgH,
      pad,
      innerW,
      innerH,
      ticks,
      dayStep,
      showTimeStop,
      showEveryPoint: perDay >= MIN_POINT_GAP_PX,
      centred,
      scaleX,
      scaleY,
      linePoints,
      areaPoints,
    };
  }, [equityQuery.data, firstBuy, horizonDays, isV3, sessions, drawn]);

  // A version 3 run waits for the calendar, so day numbers don't shift once it arrives;
  // if the calendar fails, weekends are still dropped.
  const isLoading = equityQuery.isLoading || ordersQuery.isLoading || (isV3 && sessionsQuery.isLoading);
  const what = "the returns since the first buy";
  // Without its orders the first buy is unknown, so a failed request of either kind shows no figures.
  const unread = [panelStatus(equityQuery, { what }), panelStatus(ordersQuery, { what })].find(
    (request) => request.kind === "failed" || request.kind === "refused",
  );
  const status: PanelStatus =
    unread ??
    (timeline
      ? { kind: "ready" }
      : { kind: "empty", text: equityQuery.data?.points?.length ? NO_TIMELINE[firstBuy.kind] : NO_EQUITY });
  const timelineData = !isLoading && status.kind === "ready" ? timeline : null;

  return (
    <div className="flex flex-col rounded-lg border border-line bg-surface shadow-sm overflow-hidden">
      {/* Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface-raised px-4 py-2.5">
        <div className="flex items-center gap-2">
          <span id={titleId} className="text-[13px] font-bold text-ink">
            Returns since the first buy
          </span>
          {timelineData ? (
            <span className="text-[10px] text-ink-muted">
              Day 0 is the day of this run's first buy, or the next trading day with an equity value. Returns are for the
              whole account, measured from its equity on day 0.
            </span>
          ) : null}
        </div>

        {/* Horizon Selector */}
        {timelineData ? (
        <div className="flex items-center gap-1">
          <span className="text-[11px] text-ink-faint mr-1">Horizon:</span>
          {([14, 30, 60, 90] as const).map((h) => (
            <Button
              key={h}
              type="button"
              onClick={() => setHorizonDays(h)}
              variant={horizonDays === h ? "default" : "outline"}
              size="sm"
              className="h-7 px-2.5 text-[11px]"
            >
              {h} days
            </Button>
          ))}
        </div>
        ) : null}
      </div>

      {/* Summary Scorecard */}
      {timelineData ? (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 border-b border-line bg-surface-sunk/30 p-3 text-[11px]">
          <div className="rounded border border-line/60 bg-surface px-2.5 py-1.5">
            <div className="text-[10px] text-ink-muted font-medium">First buy</div>
            <div className="font-mono text-[13px] font-bold text-ink">
              {formatDate(timelineData.day0DateStr)}
            </div>
          </div>
          <div className="rounded border border-line/60 bg-surface px-2.5 py-1.5">
            <div className="text-[10px] text-ink-muted font-medium">Equity at first buy</div>
            <div className="font-mono text-[13px] font-bold text-ink">
              {formatMoney(timelineData.baseEquity)}
            </div>
          </div>
          <div className="rounded border border-line/60 bg-surface px-2.5 py-1.5">
            <div className="text-[10px] text-ink-muted font-medium">Best return since first buy</div>
            <div className="font-mono text-[13px] font-bold text-emerald-400">
              {pct(timelineData.peakDay?.cumulativeReturnPct)}
              <span className="text-[10px] font-normal text-ink-faint ml-1">
                (day {timelineData.peakDay?.dayIndex})
              </span>
            </div>
          </div>
          <div className="rounded border border-line/60 bg-surface px-2.5 py-1.5">
            <div className="text-[10px] text-ink-muted font-medium">Return at day {timelineData.finalDay?.dayIndex}</div>
            <div className={`font-mono text-[13px] font-bold ${
              (timelineData.finalDay?.cumulativeReturnPct ?? 0) >= 0 ? "text-emerald-400" : "text-rose-400"
            }`}>
              {pct(timelineData.finalDay?.cumulativeReturnPct)}
            </div>
          </div>
        </div>
      ) : null}

      {/* Chart Canvas */}
      <div className="p-3">
        {isLoading && !unread ? (
          <div className="flex h-48 items-center justify-center text-[12px] text-ink-muted">
            Loading the returns since the first buy…
          </div>
        ) : !timelineData ? (
          <PanelState size="inline" className="min-h-[6rem] justify-center" testId="first-buy-state" status={status} />
        ) : (
          <div className="space-y-4">
            {/* Active inspection banner */}
            <div className="flex flex-wrap items-center justify-between text-[11px] font-mono pb-1 border-b border-line/40">
              {hoverDay ? (
                <div className="flex items-center gap-3">
                  <span className="font-bold text-accent">
                    Day {hoverDay.dayIndex} ({formatDate(hoverDay.date)})
                  </span>
                  <span className="text-ink">
                    Day's return: <span className={hoverDay.dailyReturnPct >= 0 ? "text-emerald-400 font-bold" : "text-rose-400 font-bold"}>
                      {pct(hoverDay.dailyReturnPct)}
                    </span>
                  </span>
                  <span className="text-ink">
                    Return since first buy: <span className={hoverDay.cumulativeReturnPct >= 0 ? "text-emerald-400 font-bold" : "text-rose-400 font-bold"}>
                      {pct(hoverDay.cumulativeReturnPct)}
                    </span>
                  </span>
                  <span className="text-ink-muted">
                    Equity: {formatMoney(hoverDay.equity)}
                  </span>
                </div>
              ) : (
                <div className="flex items-center gap-2 text-ink-faint">
                  <span>Return since first buy</span>
                  <span>· Pick a day to see it</span>
                </div>
              )}
            </div>

            {/* SVG Chart: drawn at its own pixel size; narrower than 200 px it scrolls sideways,
                by keyboard too. */}
            <div className="overflow-x-auto" tabIndex={0} role="group" aria-labelledby={titleId}>
            <svg
              ref={chartRef}
              viewBox={`0 0 ${timelineData.svgW} ${timelineData.svgH}`}
              className="block w-full min-w-[200px] h-52 select-none text-accent"
              onMouseLeave={() => setHoverDay(null)}
            >
              <defs>
                <linearGradient id="dayZeroGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="currentColor" stopOpacity="0.22" />
                  <stop offset="100%" stopColor="currentColor" stopOpacity="0.0" />
                </linearGradient>
              </defs>

              {/* Zero return reference line */}
              <line
                x1={timelineData.pad.left}
                y1={timelineData.scaleY(0)}
                x2={timelineData.svgW - timelineData.pad.right}
                y2={timelineData.scaleY(0)}
                className="stroke-ink-muted"
                strokeWidth="1.2"
              />

              {/* Day 0 Vertical Baseline Axis */}
              <line
                x1={timelineData.scaleX(0)}
                y1={timelineData.pad.top}
                x2={timelineData.scaleX(0)}
                y2={timelineData.pad.top + timelineData.innerH}
                className="stroke-ink-muted"
                strokeWidth="1.5"
              />

              {/* Grid Lines & Labels */}
              {timelineData.ticks.map((v) => {
                const y = timelineData.scaleY(v);
                return (
                  <g key={v}>
                    <line
                      x1={timelineData.pad.left}
                      y1={y}
                      x2={timelineData.svgW - timelineData.pad.right}
                      y2={y}
                      className="stroke-line"
                      strokeWidth="1"
                    />
                    <text
                      x={timelineData.pad.left - 6}
                      y={y + 4}
                      className="fill-ink-muted"
                      fontSize={LABEL_PX}
                      fontFamily="monospace"
                      textAnchor="end"
                    >
                      {pct(v)}
                    </text>
                  </g>
                );
              })}

              {/* The first buy's name, in the first row, from the Day 0 line rightwards */}
              <text
                x={timelineData.scaleX(0)}
                y={FIRST_ROW_Y}
                className="fill-ink-muted"
                fontSize={LABEL_PX}
                fontFamily="monospace"
              >
                First buy
              </text>

              {/* Day 10 Time-Stop Reference Guide, named in the second row */}
              {timelineData.showTimeStop && (
                <g>
                  <line
                    x1={timelineData.scaleX(10)}
                    y1={timelineData.pad.top}
                    x2={timelineData.scaleX(10)}
                    y2={timelineData.pad.top + timelineData.innerH}
                    className="stroke-warn"
                    strokeWidth="1"
                    strokeDasharray="4 4"
                  />
                  <text
                    x={timelineData.centred(timelineData.scaleX(10), "Day 10 (Time-Stop)".length)}
                    y={FIRST_ROW_Y + ROW_PX}
                    className="fill-current text-warn"
                    fontSize={LABEL_PX}
                    fontFamily="monospace"
                    textAnchor="middle"
                  >
                    Day 10 (Time-Stop)
                  </text>
                </g>
              )}

              {/* Area polygon */}
              <polygon points={timelineData.areaPoints} fill="url(#dayZeroGrad)" />

              {/* Cumulative Return Polyline */}
              <polyline
                points={timelineData.linePoints}
                fill="none"
                className="stroke-accent"
                strokeWidth="2.4"
                strokeLinecap="round"
                strokeLinejoin="round"
              />

              {/* Data points & Interactive Hover columns */}
              {timelineData.days.map((d) => {
                const cx = timelineData.scaleX(d.dayIndex);
                const cy = timelineData.scaleY(d.cumulativeReturnPct);
                const isHovered = hoverDay?.dayIndex === d.dayIndex;
                const colW = timelineData.innerW / Math.max(1, timelineData.days.length);

                return (
                  <g
                    key={d.dayIndex}
                    onMouseEnter={() => setHoverDay(d)}
                    className="cursor-pointer"
                  >
                    {/* Hit target */}
                    <rect
                      x={cx - colW / 2}
                      y={timelineData.pad.top}
                      width={colW}
                      height={timelineData.innerH}
                      fill="transparent"
                    />

                    {/* Point Circle: the best day's is a hollow ring */}
                    {(timelineData.showEveryPoint || d.isInitial || d.isPeak || isHovered) && (
                      <circle
                        cx={cx}
                        cy={cy}
                        r={isHovered ? 5 : d.isPeak ? 4.5 : d.isInitial ? 4 : 2.5}
                        className={d.isPeak ? "fill-surface stroke-accent" : "fill-accent stroke-surface"}
                        strokeWidth={d.isPeak || isHovered ? 2 : 1}
                      />
                    )}

                    {/* X-axis Day tick label */}
                    {d.dayIndex % timelineData.dayStep === 0 && (
                      <text
                        x={cx}
                        y={timelineData.svgH - 12}
                        className="fill-ink-muted"
                        fontSize={LABEL_PX}
                        fontFamily="monospace"
                        textAnchor="middle"
                      >
                        {d.dayIndex}
                      </text>
                    )}

                    {/* The best day's name, straight above its point and right of the return labels */}
                    {d.isPeak && (
                      <text
                        x={timelineData.centred(cx, `Best (${pct(d.cumulativeReturnPct)})`.length, timelineData.pad.left)}
                        y={cy - 10}
                        className="fill-ink"
                        fontSize={LABEL_PX}
                        fontFamily="monospace"
                        textAnchor="middle"
                        fontWeight="bold"
                      >
                        Best ({pct(d.cumulativeReturnPct)})
                      </text>
                    )}
                  </g>
                );
              })}
            </svg>
            </div>

            {/* Shifted Timeline Matrix Data Table */}
            <div className="mt-3 max-h-64 overflow-auto rounded border border-line bg-surface-sunk/40">
              <WorkspaceTable className="w-full text-left text-[11px]">
                <WorkspaceTableHeader className="sticky top-0 bg-surface-raised border-b border-line text-ink-faint font-mono text-[10px]">
                  <WorkspaceTableRow>
                    <WorkspaceTableHead className="px-3 py-1.5">Day</WorkspaceTableHead>
                    <WorkspaceTableHead className="px-3 py-1.5">Date</WorkspaceTableHead>
                    <WorkspaceTableHead className="px-3 py-1.5">Day's return</WorkspaceTableHead>
                    <WorkspaceTableHead className="px-3 py-1.5">Return since first buy</WorkspaceTableHead>
                    <WorkspaceTableHead className="px-3 py-1.5 text-right">Equity</WorkspaceTableHead>
                    <WorkspaceTableHead className="px-3 py-1.5">Note</WorkspaceTableHead>
                  </WorkspaceTableRow>
                </WorkspaceTableHeader>
                <WorkspaceTableBody className="divide-y divide-line/60 font-mono text-[10.5px]">
                  {timelineData.days.map((d) => (
                    <WorkspaceTableRow
                      key={d.dayIndex}
                      onMouseEnter={() => setHoverDay(d)}
                      onMouseLeave={() => setHoverDay(null)}
                      className={`hover:bg-accent/10 transition-colors ${
                        hoverDay?.dayIndex === d.dayIndex ? "bg-accent/15" : ""
                      }`}
                    >
                      <WorkspaceTableCell className="px-3 py-1 font-bold text-accent">
                        Day {d.dayIndex}
                      </WorkspaceTableCell>
                      <WorkspaceTableCell className="px-3 py-1 text-ink-muted">
                        {formatDate(d.date)}
                      </WorkspaceTableCell>
                      <WorkspaceTableCell className="px-3 py-1">
                        <span className={`font-semibold ${d.dailyReturnPct >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                          {pct(d.dailyReturnPct)}
                        </span>
                      </WorkspaceTableCell>
                      <WorkspaceTableCell className="px-3 py-1">
                        <span className={`font-semibold ${d.cumulativeReturnPct >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                          {pct(d.cumulativeReturnPct)}
                        </span>
                      </WorkspaceTableCell>
                      <WorkspaceTableCell className="px-3 py-1 text-right text-ink">
                        {formatMoney(d.equity)}
                      </WorkspaceTableCell>
                      <WorkspaceTableCell className="px-3 py-1">
                        {d.isInitial ? (
                          <span className="rounded bg-surface px-1.5 py-0.5 text-[9.5px] text-ink-faint border border-line">
                            First buy
                          </span>
                        ) : d.isPeak ? (
                          <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[9.5px] font-bold text-emerald-400 border border-emerald-500/40">
                            Best
                          </span>
                        ) : !isV3 && d.dayIndex === 10 ? (
                          <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[9.5px] font-semibold text-amber-300 border border-amber-500/40">
                            Time-Stop Window
                          </span>
                        ) : d.dayIndex === timelineData.finalDay?.dayIndex ? (
                          <span className="rounded bg-surface px-1.5 py-0.5 text-[9.5px] text-ink-muted border border-line">
                            End of horizon
                          </span>
                        ) : null}
                      </WorkspaceTableCell>
                    </WorkspaceTableRow>
                  ))}
                </WorkspaceTableBody>
              </WorkspaceTable>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default DayZeroShiftedTimelinePanel;
