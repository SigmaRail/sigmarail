import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type MouseEvent, type PointerEvent } from "react";
import { cn } from "../../lib/utils";
import { formatDate, formatNumber } from "../../lib/format";

/*
 * One condition's chart (#1143, ADR 0114): its rows left (a line, upper lane) and the rows only it
 * removes (bars hanging down, lower lane) on every session of a period, each lane on its own scale
 * from zero with its largest value printed at its right edge. It takes its series from its caller
 * per condition path and never fetches (reuse criterion, #1142): the period, the shared hover
 * line and the page's date come from the page around the condition list.
 *
 * When the period has more points than the chart has pixels, each pixel column draws the least
 * and most of its points as a thin range, so no session is skipped (0114 rule 5, ADR 0053). A
 * point with no count is a gap in both lanes, never a zero.
 */

/** One count over the period's points: each point's mean, least and most; `null` where not counted. */
export type ConditionStat = { mean: (number | null)[]; least: (number | null)[]; most: (number | null)[] };

/** A condition's counts, in ADR 0114's names. */
export type ConditionSeries = { left: ConditionStat; alone: ConditionStat; unknown: ConditionStat };

/** The period's points, shared by every row: each point's first and last session and how many. */
export type ChartPoints = { start: string[]; end: string[]; sessions: number[] };

/**
 * What the band shows: the series; `counting` before any (a skeleton); `stale` for an edited
 * query's old series (dimmed) until the new arrive; `empty` when there is nothing to chart (a
 * refusal, a failure, a query that doesn't check): an outline, never a flat line or zero.
 */
export type ConditionChartState = "ready" | "counting" | "stale" | "empty";

/** One pixel column's points and their counts' least and most. */
export type ChartColumn = {
  /** First and last point index. */
  from: number;
  to: number;
  start: string;
  end: string;
  sessions: number;
  left: Range;
  alone: Range;
  unknown: Range;
};
type Range = { least: number; most: number } | null;

function range(stat: ConditionStat, from: number, to: number): Range {
  let least: number | null = null;
  let most: number | null = null;
  for (let i = from; i <= to; i++) {
    const lo = stat.least[i];
    const hi = stat.most[i];
    if (lo != null) least = least == null ? lo : Math.min(least, lo);
    if (hi != null) most = most == null ? hi : Math.max(most, hi);
  }
  return least == null || most == null ? null : { least, most };
}

/**
 * The chart's columns at `width` pixels: one per point while they fit, else each pixel column
 * holding consecutive points, every point in exactly one column.
 */
export function chartColumns(points: ChartPoints, series: ConditionSeries, width: number): ChartColumn[] {
  const n = points.start.length;
  const w = Math.max(1, Math.floor(width));
  const count = Math.min(n, w);
  const columns: ChartColumn[] = [];
  for (let c = 0; c < count; c++) {
    const from = Math.floor((c * n) / count);
    const to = Math.floor(((c + 1) * n) / count) - 1;
    let sessions = 0;
    for (let i = from; i <= to; i++) sessions += points.sessions[i] ?? 0;
    columns.push({
      from,
      to,
      start: points.start[from]!,
      end: points.end[to]!,
      sessions,
      left: range(series.left, from, to),
      alone: range(series.alone, from, to),
      unknown: range(series.unknown, from, to),
    });
  }
  return columns;
}

/** The column holding point `i`. */
export function columnOf(columns: ChartColumn[], i: number): number {
  return columns.findIndex((c) => i >= c.from && i <= c.to);
}

/** The column whose sessions hold `date`, or -1. */
export function columnOfDate(columns: ChartColumn[], date: string): number {
  return columns.findIndex((c) => c.start <= date && date <= c.end);
}

const MONTH = /^(\d+) (\w+) (\d+)$/;

/** "3 Mar 2026"; "3–7 Mar 2026"; "28 Feb – 6 Mar 2026"; "30 Dec 2025 – 3 Jan 2026". */
export function sessionSpan(start: string, end: string): string {
  const a = formatDate(start);
  if (start === end) return a;
  const b = formatDate(end);
  const [, da, ma, ya] = MONTH.exec(a) ?? [];
  const [, db, mb, yb] = MONTH.exec(b) ?? [];
  if (ya !== yb) return `${a} – ${b}`;
  if (ma !== mb) return `${da} ${ma} – ${b}`;
  return `${da}–${db} ${mb} ${yb}`;
}

const n = (v: number) => formatNumber(v);

/**
 * The readout for one column, in the words agreed on #1143:
 * "3 Mar 2026: 2,451 left · −13 alone · 129 unknown", "3 Mar 2026: not counted.", or with least
 * and most, "3–7 Mar 2026, 5 sessions: 2,402–2,451 left · −9 to −13 alone · 120–129 unknown".
 */
export function readoutText(column: ChartColumn): string {
  const when = sessionSpan(column.start, column.end);
  const { left, alone, unknown } = column;
  if (!left || !alone || !unknown) return `${when}: not counted.`;
  const span = (r: { least: number; most: number }) => (r.least === r.most ? n(r.least) : `${n(r.least)}–${n(r.most)}`);
  // As the counts line writes it: "none alone" when it removes no row (#833).
  const minus = (v: number) => (v === 0 ? "0" : `−${n(v)}`);
  const removed = (r: { least: number; most: number }) =>
    r.least === r.most ? (r.least === 0 ? "none" : minus(r.least)) : `${minus(r.least)} to ${minus(r.most)}`;
  const head = column.sessions > 1 ? `${when}, ${n(column.sessions)} sessions` : when;
  return `${head}: ${span(left)} left · ${removed(alone)} alone · ${span(unknown)} unknown`;
}

/** A lane's largest value as printed at its right edge: "2,612" for left, "−61" for alone. */
export function laneMaxima(columns: ChartColumn[]): { left: number | null; alone: number | null } {
  let left: number | null = null;
  let alone: number | null = null;
  for (const c of columns) {
    if (c.left) left = Math.max(left ?? 0, c.left.most);
    if (c.alone) alone = Math.max(alone ?? 0, c.alone.most);
  }
  // A period with no counted session has no largest value: none is printed, never 0.
  return { left, alone };
}

/** The chart's width in pixels, measured; `fallback` where nothing measures (tests, first paint). */
function useWidth(fallback: number) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(fallback);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (el.clientWidth > 0) setWidth(el.clientWidth);
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      const w = entry?.contentRect.width ?? 0;
      if (w > 0) setWidth(Math.round(w));
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}

// Lanes in the 40 px band: left in the upper 26 px, alone in the lower 12 px, 2 px between.
const HEIGHT = 40;
const UPPER = { top: 2, bottom: 25 };
const LOWER = { top: 28, bottom: 40 };

export type V3ConditionChartProps = {
  /** The condition, as the readout and keyboard name it: "Condition 2". */
  label: string;
  state: ConditionChartState;
  points: ChartPoints | null;
  series: ConditionSeries | null;
  /** The page's date: a solid line on its session. */
  date: string;
  /** The hovered point, shared by every row's chart; null for none. */
  hovered: number | null;
  /** This row shows the readout for the hovered point. */
  readout: boolean;
  onHover: (point: number | null, here: boolean) => void;
  /** Show this date: rows, counts and results move to it. */
  onPick: (date: string) => void;
  /** The width to draw before the band is measured. */
  initialWidth?: number;
  /** Open as tapped (the story's tablet state). */
  initialTouched?: boolean;
};

/** A condition's left and alone over the period (#1143). */
export function V3ConditionChart({
  label,
  state,
  points,
  series,
  date,
  hovered,
  readout,
  onHover,
  onPick,
  initialWidth = 600,
  initialTouched = false,
}: V3ConditionChartProps) {
  const { ref, width } = useWidth(initialWidth);
  // A tap shows the readout and "Show this date"; only that button changes the date (#1143 point 8).
  const [touched, setTouched] = useState(initialTouched);
  // The hover readout sits beside the date's counts (the row's next line) when both fit, else over
  // the top lane. Measured after each move; the counts are the element after the chart's band.
  const readoutRef = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState<"beside" | "over">("over");
  useLayoutEffect(() => {
    const box = readoutRef.current;
    const band = ref.current?.parentElement;
    if (!box || !band) return;
    const counts = band.nextElementSibling?.firstElementChild ?? band.nextElementSibling;
    const room = band.clientWidth - (counts ? (counts as HTMLElement).offsetWidth : 0) - 12;
    setPlace(box.offsetWidth > 0 && box.offsetWidth <= room ? "beside" : "over");
  });
  const pointer = useRef<string>("mouse");
  useEffect(() => {
    if (!readout) setTouched(false);
  }, [readout]);

  if (state === "counting" || !points || !series || points.start.length === 0) {
    return (
      <div
        ref={ref}
        data-testid="condition-chart"
        data-state={state === "counting" ? "counting" : "empty"}
        className={cn(
          "h-10 w-full rounded",
          // A still, pale band: the period line says what is counted (#1000: no bare pulse).
          state === "counting" ? "bg-surface-sunk" : "border border-dashed border-line",
        )}
      />
    );
  }
  if (state === "empty") {
    return <div ref={ref} data-testid="condition-chart" data-state="empty" className="h-10 w-full rounded border border-dashed border-line" />;
  }

  const columns = chartColumns(points, series, width);
  const step = width / columns.length;
  const x = (c: number) => (c + 0.5) * step;
  const max = laneMaxima(columns);
  const yLeft = (v: number) => (max.left ? UPPER.bottom - (v / max.left) * (UPPER.bottom - UPPER.top) : UPPER.bottom);
  const hAlone = (v: number) => (max.alone ? (v / max.alone) * (LOWER.bottom - LOWER.top) : 0);

  // The line through each run of counted columns; a gap where a column has no count.
  const runs: string[] = [];
  let run: string[] = [];
  columns.forEach((c, i) => {
    if (c.left) run.push(`${x(i).toFixed(1)},${yLeft(c.left.most).toFixed(1)}`);
    else if (run.length) {
      runs.push(run.join(" "));
      run = [];
    }
  });
  if (run.length) runs.push(run.join(" "));

  const hoveredColumn = hovered == null ? -1 : columnOf(columns, hovered);
  const dateColumn = columnOfDate(columns, date);
  const shown = hoveredColumn >= 0 ? columns[hoveredColumn]! : null;

  const columnAt = (clientX: number, el: Element) => {
    const rect = el.getBoundingClientRect();
    const c = Math.floor(((clientX - rect.left) / (rect.width || width)) * columns.length);
    return Number.isFinite(c) ? Math.max(0, Math.min(columns.length - 1, c)) : 0;
  };
  const move = (event: PointerEvent<SVGSVGElement>) => {
    if (event.pointerType === "touch") return;
    onHover(columns[columnAt(event.clientX, event.currentTarget)]!.from, true);
  };
  const tap = (event: PointerEvent<SVGSVGElement>) => {
    pointer.current = event.pointerType;
    const c = columns[columnAt(event.clientX, event.currentTarget)]!;
    if (event.pointerType === "touch") {
      setTouched(true);
      onHover(c.from, true);
    }
  };
  const click = (event: MouseEvent<SVGSVGElement>) => {
    if (pointer.current === "touch") return;
    onPick(columns[columnAt(event.clientX, event.currentTarget)]!.end);
  };
  const key = (event: KeyboardEvent<HTMLDivElement>) => {
    const at = hoveredColumn >= 0 ? hoveredColumn : dateColumn >= 0 ? dateColumn : columns.length - 1;
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      const next = Math.max(0, Math.min(columns.length - 1, at + (event.key === "ArrowLeft" ? -1 : 1)));
      onHover(columns[next]!.from, true);
    } else if (event.key === "Enter" && shown) {
      event.preventDefault();
      onPick(shown.end);
    } else if (event.key === "Escape") {
      onHover(null, false);
    }
  };

  return (
    <div
      ref={ref}
      data-testid="condition-chart"
      data-state={state}
      role="group"
      tabIndex={0}
      aria-label={`${label}: rows left and rows removed alone over the period. Left and Right move by one session; Enter shows that date.`}
      className={cn(
        "relative w-full rounded focus:outline-none focus-visible:ring-1 focus-visible:ring-accent",
        state === "stale" && "opacity-40",
      )}
      onKeyDown={key}
      onBlur={() => onHover(null, false)}
    >
      {/* The 40 px band: lanes, lines and maxima; a tapped readout goes under it, never over it. */}
      <div className="relative h-10">
      <svg
        width="100%"
        height={HEIGHT}
        viewBox={`0 0 ${width} ${HEIGHT}`}
        preserveAspectRatio="none"
        className="block cursor-crosshair touch-pan-y overflow-visible"
        onPointerMove={move}
        onPointerDown={tap}
        onPointerLeave={(event) => {
          if (event.pointerType !== "touch") onHover(null, false);
        }}
        onClick={click}
      >
        <rect x={0} y={0} width={width} height={HEIGHT} className="fill-surface-sunk" opacity={0.35} />
        {columns.map((c, i) =>
          c.left && c.left.least !== c.left.most ? (
            <line
              key={`l${i}`}
              data-testid="condition-chart-left-range"
              x1={x(i)}
              x2={x(i)}
              y1={yLeft(c.left.most)}
              y2={yLeft(c.left.least)}
              className="stroke-accent"
              strokeWidth={Math.max(1, step - 0.25)}
              opacity={0.45}
              vectorEffect="non-scaling-stroke"
            />
          ) : null,
        )}
        {runs.map((pts, i) =>
          pts.includes(" ") ? (
            <polyline
              key={`r${i}`}
              data-testid="condition-chart-left"
              points={pts}
              fill="none"
              className="stroke-accent"
              strokeWidth={1.25}
              vectorEffect="non-scaling-stroke"
            />
          ) : (
            <circle key={`r${i}`} data-testid="condition-chart-left" cx={pts.split(",")[0]} cy={pts.split(",")[1]} r={1} className="fill-accent" />
          ),
        )}
        {columns.map((c, i) =>
          c.alone ? (
            <g key={`a${i}`} data-testid="condition-chart-alone">
              <rect
                x={x(i) - Math.max(0.5, step / 2 - 0.5)}
                y={LOWER.top}
                width={Math.max(1, step - 1)}
                height={hAlone(c.alone.most)}
                className="fill-danger"
                opacity={c.alone.least === c.alone.most ? 0.8 : 0.4}
              />
              {c.alone.least !== c.alone.most ? (
                <rect
                  x={x(i) - Math.max(0.5, step / 2 - 0.5)}
                  y={LOWER.top}
                  width={Math.max(1, step - 1)}
                  height={hAlone(c.alone.least)}
                  className="fill-danger"
                  opacity={0.8}
                />
              ) : null}
            </g>
          ) : null,
        )}
        <line x1={0} x2={width} y1={LOWER.top - 0.5} y2={LOWER.top - 0.5} className="stroke-line" strokeWidth={1} vectorEffect="non-scaling-stroke" />
        {dateColumn >= 0 ? (
          <line
            data-testid="condition-chart-date"
            x1={x(dateColumn)}
            x2={x(dateColumn)}
            y1={0}
            y2={HEIGHT}
            className="stroke-ink"
            strokeWidth={1.5}
            vectorEffect="non-scaling-stroke"
          />
        ) : null}
        {hoveredColumn >= 0 ? (
          <line
            data-testid="condition-chart-hover"
            x1={x(hoveredColumn)}
            x2={x(hoveredColumn)}
            y1={0}
            y2={HEIGHT}
            className="stroke-ink-muted"
            strokeWidth={1}
            strokeDasharray="2 2"
            vectorEffect="non-scaling-stroke"
          />
        ) : null}
      </svg>
      {max.left != null ? (
      <span
        data-testid="condition-chart-max-left"
        title="Most rows left on one session in this period."
        className="pointer-events-auto absolute right-0.5 top-0 rounded bg-surface px-0.5 text-[9px] leading-none tabular-nums text-ink-muted"
      >
        {n(max.left)}
      </span>
      ) : null}
      {max.alone != null ? (
      <span
        data-testid="condition-chart-max-alone"
        title="Most rows removed by this condition alone on one session in this period."
        className="pointer-events-auto absolute bottom-0 right-0.5 rounded bg-surface px-0.5 text-[9px] leading-none tabular-nums text-ink-muted"
      >
        {max.alone > 0 ? `−${n(max.alone)}` : "0"}
      </span>
      ) : null}
      </div>
      {readout && shown && !touched ? (
        // Hover and keyboard: never over the sentence or the date's counts (#1143 story review):
        // beside the counts when it fits, else over the top lane.
        <div
          ref={readoutRef}
          role="status"
          data-testid="condition-chart-readout"
          data-place={place}
          className={cn(
            "pointer-events-none absolute z-20 whitespace-nowrap rounded border border-line bg-surface px-1.5 py-0.5 text-[11px] leading-tight tabular-nums text-ink shadow-sm",
            place === "beside" ? "right-0 top-full mt-0.5" : "top-0",
            place === "over" && (x(hoveredColumn) < width / 2 ? "left-0" : "right-0"),
          )}
        >
          {readoutText(shown)}
        </div>
      ) : null}
      {readout && shown && touched ? (
        // A tap: the readout and Show this date in the row's flow, under the chart, so it covers nothing.
        <div role="status" data-testid="condition-chart-readout" data-place="tapped"
          className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] tabular-nums text-ink">
          <span>{readoutText(shown)}</span>
          <button
            type="button"
            data-learn-pass=""
            className="h-11 shrink-0 rounded border border-line px-3 text-accent hover:bg-surface-raised"
            onClick={() => {
              setTouched(false);
              onPick(shown.end);
            }}
          >
            Show this date
          </button>
        </div>
      ) : null}
    </div>
  );
}
