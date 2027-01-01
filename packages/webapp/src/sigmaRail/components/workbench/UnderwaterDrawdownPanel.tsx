
const DRAWDOWN_STEPS = [0.01, 0.02, 0.05, 0.1, 0.2, 0.25, 0.5];

/**
 * Even ticks from 0 down to the axis's deepest point, at most six, on a round step: an 18.5%
 * drawdown ticks 0, −5%, −10%, −15% (#1003 step 7). A chart below zero keeps its negative ticks.
 */
export function drawdownTicks(minPct: number): number[] {
  const depth = Math.max(0, -minPct);
  const step = DRAWDOWN_STEPS.find((s) => depth / s <= 5) ?? 0.5;
  const ticks: number[] = [];
  for (let i = 0; i * step <= depth + 1e-9; i += 1) ticks.push(i === 0 ? 0 : -Math.round(i * step * 100) / 100);
  return ticks;
}
import {
  Table as WorkspaceTable,
  TableBody as WorkspaceTableBody,
  TableCell as WorkspaceTableCell,
  TableHead as WorkspaceTableHead,
  TableHeader as WorkspaceTableHeader,
  TableRow as WorkspaceTableRow,
} from "@sb/webapp-core/components/ui/table";
import { useState, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { runDrawdownsQuery } from "../../lib/runDetailQueries";
import { formatDate, formatDuration, formatMoney, formatPercent } from "../../lib/format";
import { measureLabel, useMeasureTerms } from "../../lib/measures";
import { PanelState, panelStatus } from "../PanelState";
import { PointsNote } from "../PointsNote";

/** A drawdown is a size: one decimal, no sign (#1003). */
const depth = (fraction: number) => formatPercent(fraction, { sign: "none" });

export function UnderwaterDrawdownPanel({ runId }: { runId: string }) {
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);

  const query = useQuery({
    ...runDrawdownsQuery(runId),
    enabled: Boolean(runId),
  });

  const series = query.data?.series ?? [];
  const episodes = query.data?.episodes ?? [];
  const maxDrawdown = query.data?.max_drawdown;
  const currentDrawdown = query.data?.current_drawdown;
  const status = panelStatus(query, {
    what: "the drawdowns",
    empty: (answer) =>
      answer.series.length === 0
        ? { text: "Drawdowns can't be calculated because this run's equity history isn't available." }
        : null,
  });
  const ready = status.kind === "ready";
  const terms = useMeasureTerms();

  const chartData = useMemo(() => {
    if (series.length === 0) return null;

    let minDD = 0;
    for (const p of series) {
      if (p.drawdown_pct < minDD) minDD = p.drawdown_pct;
    }

    const minPct = Math.min(-0.02, minDD * 1.15); // minimum floor for chart visibility
    const maxPct = 0.002;

    const width = 800;
    const height = 180;
    const pad = { top: 15, right: 55, bottom: 25, left: 15 };
    const chartW = width - pad.left - pad.right;
    const chartH = height - pad.top - pad.bottom;

    const scaleX = (idx: number) => pad.left + (idx / (series.length - 1 || 1)) * chartW;
    const scaleY = (val: number) => pad.top + ((0 - val) / (0 - minPct || 1)) * chartH;

    const linePoints = series.map((p, i) => `${scaleX(i)},${scaleY(p.drawdown_pct)}`).join(" ");
    const areaPoints = `${scaleX(0)},${scaleY(0)} ` + linePoints + ` ${scaleX(series.length - 1)},${scaleY(0)}`;

    return {
      width,
      height,
      minPct,
      maxPct,
      pad,
      chartW,
      chartH,
      scaleX,
      scaleY,
      linePoints,
      areaPoints,
    };
  }, [series]);

  const activeIdx = hoverIndex !== null ? hoverIndex : (series.length > 0 ? series.length - 1 : null);
  const activePt = activeIdx !== null ? series[activeIdx] : null;

  return (
    <div className="flex flex-col rounded-lg border border-line bg-surface shadow-sm overflow-hidden">
      {/* Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface-raised px-4 py-2.5">
        <div className="flex items-center gap-2">
          <span className="text-[13px] font-semibold text-heading">
            Drawdowns and recoveries
          </span>
          {ready && maxDrawdown != null ? (
            <span className="rounded bg-negative-soft px-2 py-0.5 font-mono text-[10.5px] font-bold text-negative">
              {measureLabel("max_drawdown", terms ?? {})} {depth(maxDrawdown)}
            </span>
          ) : null}
          {ready && currentDrawdown != null ? (
            <span className="rounded bg-surface-sunk px-2 py-0.5 font-mono text-[10.5px] text-ink-muted">
              Now {depth(currentDrawdown)} below the peak
            </span>
          ) : null}
        </div>
      </div>

      {/* Underwater Area Chart */}
      <div className="p-3 border-b border-line">
        {!ready || !chartData ? (
          <PanelState size="inline" className="min-h-[6rem] justify-center" testId="drawdowns-state" status={status} />
        ) : (
          <div className="relative">
            {/* Hover Legend Line */}
            {activePt ? (
              <div data-testid="drawdown-legend" className="flex flex-wrap items-center gap-4 pb-1.5 text-[11px] font-mono">
                <span className="font-bold text-ink">{formatDate(activePt.date)}</span>
                <span className="font-bold text-negative">
                  Drawdown {depth(activePt.drawdown_pct)}
                </span>
                <span className="text-ink-muted">
                  Equity {formatMoney(activePt.equity)} (peak {formatMoney(activePt.peak)})
                </span>
              </div>
            ) : null}

            <svg
              viewBox={`0 0 ${chartData.width} ${chartData.height}`}
              className="w-full h-36 select-none"
              onMouseLeave={() => setHoverIndex(null)}
            >
              <defs>
                <linearGradient id="ddGradient" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#f43f5e" stopOpacity="0.10" />
                  <stop offset="100%" stopColor="#f43f5e" stopOpacity="0.45" />
                </linearGradient>
              </defs>

              {/* Grid Lines */}
              {drawdownTicks(chartData.minPct).map((dd) => {
                const y = chartData.scaleY(dd);
                return (
                  <g key={dd}>
                    <line
                      x1={chartData.pad.left}
                      y1={y}
                      x2={chartData.width - chartData.pad.right}
                      y2={y}
                      stroke="#27272a"
                      strokeWidth="1"
                      strokeDasharray="3 3"
                    />
                    <text
                      x={chartData.width - chartData.pad.right + 6}
                      y={y + 3}
                      fill="#71717a"
                      fontSize="9.5"
                      fontFamily="monospace"
                    >
                      {formatPercent(dd, { digits: 0 })}
                    </text>
                  </g>
                );
              })}

              {/* Baseline 0% line */}
              <line
                x1={chartData.pad.left}
                y1={chartData.scaleY(0)}
                x2={chartData.width - chartData.pad.right}
                y2={chartData.scaleY(0)}
                stroke="#71717a"
                strokeWidth="1.2"
              />

              {/* Drawdown Area & Polyline */}
              <polygon points={chartData.areaPoints} fill="url(#ddGradient)" />
              <polyline
                points={chartData.linePoints}
                fill="none"
                stroke="#f43f5e"
                strokeWidth="1.8"
                strokeLinecap="round"
              />

              {/* Hover Cursor */}
              {series.map((p, i) => {
                const x = chartData.scaleX(i);
                const colW = chartData.chartW / (series.length || 1);
                return (
                  <g key={`${p.date}-${i}`} onMouseEnter={() => setHoverIndex(i)} className="cursor-pointer">
                    <rect
                      x={x - colW / 2}
                      y={chartData.pad.top}
                      width={colW}
                      height={chartData.chartH}
                      fill="transparent"
                    />
                    {hoverIndex === i ? (
                      <g>
                        <line
                          x1={x}
                          y1={chartData.pad.top}
                          x2={x}
                          y2={chartData.pad.top + chartData.chartH}
                          stroke="#38bdf8"
                          strokeWidth="1"
                          strokeDasharray="2 2"
                        />
                        <circle cx={x} cy={chartData.scaleY(p.drawdown_pct)} r="4" fill="#f43f5e" />
                      </g>
                    ) : null}
                  </g>
                );
              })}
            </svg>
            <PointsNote note={query.data?.points_note} />
          </div>
        )}
      </div>

      {/* Worst Drawdowns Table */}
      {ready ? (
      <div className="p-3 bg-surface-sunk/30">
        <div className="text-[12px] pb-2 font-semibold text-heading">
          Worst drawdowns
        </div>
        {episodes.length === 0 ? (
          <div className="text-[11px] text-ink-muted">No significant drawdowns recorded.</div>
        ) : (
          <div className="overflow-x-auto">
            <WorkspaceTable className="w-full text-left text-[11px]">
              <WorkspaceTableHeader className="border-b border-line bg-surface text-ink-faint">
                <WorkspaceTableRow>
                  <WorkspaceTableHead className="px-3 py-1.5 font-medium">Rank</WorkspaceTableHead>
                  <WorkspaceTableHead className="px-3 py-1.5 font-medium">Depth</WorkspaceTableHead>
                  <WorkspaceTableHead className="px-3 py-1.5 font-medium">Peak</WorkspaceTableHead>
                  <WorkspaceTableHead className="px-3 py-1.5 font-medium">Trough</WorkspaceTableHead>
                  <WorkspaceTableHead className="px-3 py-1.5 font-medium">Recovered</WorkspaceTableHead>
                  <WorkspaceTableHead className="px-3 py-1.5 font-medium">Length</WorkspaceTableHead>
                  <WorkspaceTableHead className="px-3 py-1.5 font-medium">Status</WorkspaceTableHead>
                </WorkspaceTableRow>
              </WorkspaceTableHeader>
              <WorkspaceTableBody className="divide-y divide-line/60">
                {episodes.map((ep, idx) => (
                  <WorkspaceTableRow key={`${ep.peak_date}-${idx}`} className="hover:bg-surface-sunk/60">
                    <WorkspaceTableCell className="px-3 py-1.5 font-bold text-ink font-mono">#{idx + 1}</WorkspaceTableCell>
                    <WorkspaceTableCell className="px-3 py-1.5 font-bold font-mono text-negative">
                      {depth(ep.depth_pct)}
                    </WorkspaceTableCell>
                    <WorkspaceTableCell className="whitespace-nowrap px-3 py-1.5 text-ink">{formatDate(ep.peak_date)}</WorkspaceTableCell>
                    <WorkspaceTableCell className="whitespace-nowrap px-3 py-1.5 text-ink">{formatDate(ep.trough_date)}</WorkspaceTableCell>
                    <WorkspaceTableCell className="whitespace-nowrap px-3 py-1.5 text-ink-muted">
                      {formatDate(ep.recovery_date || null)}
                    </WorkspaceTableCell>
                    <WorkspaceTableCell className="whitespace-nowrap px-3 py-1.5 text-ink">
                      {formatDuration(ep.duration_days)}
                    </WorkspaceTableCell>
                    <WorkspaceTableCell className="px-3 py-1.5">
                      <span
                        className={`rounded px-1.5 py-0.5 text-[9.5px] font-bold ${
                          ep.status === "Recovered"
                            ? "bg-positive-soft text-positive"
                            : "bg-caution-soft text-caution"
                        }`}
                      >
                        {ep.status}
                      </span>
                    </WorkspaceTableCell>
                  </WorkspaceTableRow>
                ))}
              </WorkspaceTableBody>
            </WorkspaceTable>
          </div>
        )}
      </div>
      ) : null}
    </div>
  );
}
