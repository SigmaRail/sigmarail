import { useMemo, useState } from "react";
import { compareSectorNames, sectorColor } from "./sectorColors";

type Props = {
  dates: string[];
  memberCounts: number[];
  sectorCounts: Array<{ date: string; sector: string; count: number }>;
  height?: number;
  onHoverDate?: (date: string | null) => void;
  onClickDate?: (date: string) => void;
  /** The picked session, marked on the chart (#750): the last charted date on or before it. */
  markDate?: string | null;
  /** The member line's legend name, e.g. "Query rows" on the Universe page (#750). */
  memberLabel?: string;
  /**
   * A second member line from another source (#750: members after the rules, from a run), by date.
   * Its dates need not be charted dates: each is placed on the chart's time scale. Its legend shows
   * whenever it is set: `label` when some of it falls in the window, else `outsideLabel` (#810 review).
   */
  afterRules?: { counts: ReadonlyMap<string, number>; label: string; outsideLabel: string } | null;
};

const dayOf = (date: string) => Date.parse(`${date.slice(0, 10)}T00:00:00Z`);

/**
 * Where a date falls on the charted dates, as a fractional index, or null outside them. The
 * charted dates may be a sample of the sessions, so a date between two of them is placed by time.
 */
export function positionOf(dates: readonly string[], date: string): number | null {
  const last = dates.length - 1;
  if (last < 0 || date < dates[0]! || date > dates[last]!) return null;
  for (let i = 0; i < last; i++) {
    const from = dates[i]!;
    const to = dates[i + 1]!;
    if (date === from) return i;
    if (date < to) {
      const span = dayOf(to) - dayOf(from);
      return span > 0 ? i + (dayOf(date) - dayOf(from)) / span : i;
    }
  }
  return last;
}

const VIEW_WIDTH = 1000;
const VIEW_HEIGHT = 176;
const PLOT = { left: 42, right: 46, top: 8, bottom: 26 };

function shortDate(date: string): string {
  return date.length >= 10 ? `${date.slice(5, 7)}-${date.slice(8, 10)}-${date.slice(2, 4)}` : date;
}

export function SectorMembershipAreaChart({
  dates,
  memberCounts,
  sectorCounts,
  height = 148,
  onHoverDate,
  onClickDate,
  markDate = null,
  memberLabel = "Members",
  afterRules = null,
}: Props) {
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);
  const data = useMemo(() => {
    const sectors = [...new Set(sectorCounts.map((row) => row.sector))].sort(compareSectorNames);
    const countsByDate = new Map<string, Map<string, number>>();
    for (const row of sectorCounts) {
      const bySector = countsByDate.get(row.date) ?? new Map<string, number>();
      bySector.set(row.sector, (bySector.get(row.sector) ?? 0) + row.count);
      countsByDate.set(row.date, bySector);
    }
    const totals = dates.map((date, index) => {
      const values = countsByDate.get(date);
      return values
        ? [...values.values()].reduce((sum, count) => sum + count, 0)
        : memberCounts[index] ?? 0;
    });
    const percentages = dates.map((date, index) => {
      const values = countsByDate.get(date);
      const total = totals[index] ?? 0;
      return sectors.map((sector) => total > 0 ? ((values?.get(sector) ?? 0) / total) * 100 : 0);
    });
    return { sectors, totals, percentages };
  }, [dates, memberCounts, sectorCounts]);

  if (dates.length < 2 || data.sectors.length === 0) {
    return (
      <p className="font-mono text-[10px] text-ink-faint">
        Sector share needs at least two membership dates with sector data.
      </p>
    );
  }

  const plotWidth = VIEW_WIDTH - PLOT.left - PLOT.right;
  const plotHeight = VIEW_HEIGHT - PLOT.top - PLOT.bottom;
  // The run line is drawn on the same sessions as the query line: over a sampled window its every
  // session against the query's sampled ones looked like two different counts (#881).
  const shownDates = new Set(dates);
  const afterPoints = afterRules
    ? [...afterRules.counts.entries()]
        .filter(([date]) => shownDates.has(date))
        .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
        .flatMap(([date, count]) => {
          const index = positionOf(dates, date);
          return index == null ? [] : [{ index, count }];
        })
    : [];
  const scaleValues = [...data.totals, ...afterPoints.map((p) => p.count)];
  const minMembers = Math.min(...scaleValues);
  const maxMembers = Math.max(...scaleValues);
  const xAt = (index: number) => PLOT.left + (index / (dates.length - 1)) * plotWidth;
  const yAt = (percent: number) => PLOT.top + ((100 - percent) / 100) * plotHeight;
  const yMembersAt = (count: number) => {
    const relative = maxMembers === minMembers ? 0.5 : (count - minMembers) / (maxMembers - minMembers);
    return PLOT.top + (1 - relative) * plotHeight;
  };
  const stackedBounds = dates.map((_, dateIndex) => {
    let cumulative = 0;
    return data.sectors.map((_, sectorIndex) => {
      const lower = cumulative;
      cumulative += data.percentages[dateIndex]?.[sectorIndex] ?? 0;
      return { lower, upper: cumulative };
    });
  });
  const paths = data.sectors.map((sector, sectorIndex) => {
    const topPoints = stackedBounds.map((bounds, index) => `${xAt(index)},${yAt(bounds[sectorIndex]?.upper ?? 0)}`);
    const bottomPoints = stackedBounds
      .map((bounds, index) => `${xAt(index)},${yAt(bounds[sectorIndex]?.lower ?? 0)}`)
      .reverse();
    return { sector, points: [...topPoints, ...bottomPoints].join(" "), color: sectorColor(sector).hex };
  });

  const indexAtPointer = (clientX: number, bounds: DOMRect) => {
    const viewX = (clientX - bounds.left) / bounds.width * VIEW_WIDTH;
    const normalized = Math.min(1, Math.max(0, (viewX - PLOT.left) / plotWidth));
    return Math.round(normalized * (dates.length - 1));
  };
  let markIndex: number | null = null;
  if (markDate) {
    for (let i = dates.length - 1; i >= 0; i--) {
      if (dates[i]! <= markDate) {
        markIndex = i;
        break;
      }
    }
  }
  const afterLine = afterPoints.map((p) => `${xAt(p.index)},${yMembersAt(p.count)}`).join(" ");
  const memberLine = data.totals.map((count, index) => `${xAt(index)},${yMembersAt(count)}`).join(" ");

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2 font-mono text-[10px] text-ink-muted">
        <span>Sector mix · 100% stacked</span>
        <span>Area: member share · Line: member count (right scale)</span>
      </div>
      <div
        className="relative w-full touch-pan-y overflow-hidden rounded border border-line bg-surface"
        style={{ height }}
        onPointerMove={(event) => {
          const index = indexAtPointer(event.clientX, event.currentTarget.getBoundingClientRect());
          setHoverIndex(index);
          onHoverDate?.(dates[index] ?? null);
        }}
        onPointerLeave={() => {
          setHoverIndex(null);
          onHoverDate?.(null);
        }}
        onClick={(event) => {
          const index = indexAtPointer(event.clientX, event.currentTarget.getBoundingClientRect());
          const date = dates[index];
          if (date) onClickDate?.(date);
        }}
        role="img"
        aria-label="100 percent stacked sector membership over time"
      >
        <svg viewBox={`0 0 ${VIEW_WIDTH} ${VIEW_HEIGHT}`} className="h-full w-full" preserveAspectRatio="none" aria-hidden="true">
          {paths.map((path) => (
            <polygon key={path.sector} points={path.points} fill={path.color} fillOpacity="0.72" />
          ))}
          {[0, 25, 50, 75, 100].map((value) => {
            const y = yAt(value);
            return (
              <g key={value}>
                <line x1={PLOT.left} x2={VIEW_WIDTH - PLOT.right} y1={y} y2={y} stroke="rgba(148,163,184,0.18)" strokeDasharray="3 4" />
                <text x={PLOT.left - 7} y={y + 3} textAnchor="end" fill="#94a3b8" fontSize="9">{value}%</text>
              </g>
            );
          })}
          <polyline points={memberLine} fill="none" stroke="#e2e8f0" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
          {afterPoints.length ? (
            <polyline
              data-testid="sector-chart-after-rules"
              points={afterLine}
              fill="none"
              stroke="#38bdf8"
              strokeWidth="2"
              strokeDasharray="5 3"
              strokeLinejoin="round"
              vectorEffect="non-scaling-stroke"
            />
          ) : null}
          <text x={VIEW_WIDTH - 4} y={PLOT.top + 3} textAnchor="end" fill="#e2e8f0" fontSize="9">{maxMembers.toLocaleString()}</text>
          <text x={VIEW_WIDTH - 4} y={VIEW_HEIGHT - PLOT.bottom + 3} textAnchor="end" fill="#e2e8f0" fontSize="9">{minMembers.toLocaleString()}</text>
          {markIndex != null ? (
            <line
              data-testid="sector-chart-mark"
              data-date={dates[markIndex]}
              x1={xAt(markIndex)}
              x2={xAt(markIndex)}
              y1={PLOT.top}
              y2={VIEW_HEIGHT - PLOT.bottom}
              stroke="#f59e0b"
              strokeWidth="2"
              vectorEffect="non-scaling-stroke"
            />
          ) : null}
          {hoverIndex != null ? (
            <line x1={xAt(hoverIndex)} x2={xAt(hoverIndex)} y1={PLOT.top} y2={VIEW_HEIGHT - PLOT.bottom} stroke="rgba(226,232,240,0.72)" strokeDasharray="3 3" />
          ) : null}
          {[0, Math.floor((dates.length - 1) / 2), dates.length - 1].filter((value, i, all) => all.indexOf(value) === i).map((index) => (
            <text key={`${dates[index]}-${index}`} x={xAt(index)} y={VIEW_HEIGHT - 7} textAnchor={index === 0 ? "start" : index === dates.length - 1 ? "end" : "middle"} fill="#94a3b8" fontSize="9">
              {shortDate(dates[index]!)}
            </text>
          ))}
        </svg>
      </div>
      <div className="flex flex-wrap gap-x-3 gap-y-1 text-[9px] text-ink-muted">
        <span className="inline-flex items-center gap-1">
          <span className="h-0.5 w-3 bg-slate-200" />
          {memberLabel}
        </span>
        {afterRules ? (
          <span className="inline-flex items-center gap-1" data-testid="sector-chart-after-rules-legend">
            <span className="h-0.5 w-3 border-t-2 border-dashed border-sky-400" />
            {afterPoints.length ? afterRules.label : afterRules.outsideLabel}
          </span>
        ) : null}
        {data.sectors.map((sector) => (
          <span key={sector} className="inline-flex items-center gap-1">
            <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: sectorColor(sector).hex }} />
            {sector}
          </span>
        ))}
      </div>
    </div>
  );
}
