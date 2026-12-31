import { formatDate, formatMoney, formatPercent } from "../../lib/format";

/** A share of equity held in percent units (85.3 means 85.3%), to one decimal (#1003). */
export function exposurePercent(value: number | null | undefined): string {
  return formatPercent(value == null ? value : value / 100);
}
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { runExposureQuery } from "../../lib/runDetailQueries";
import { PanelState, panelStatus } from "../PanelState";

const EXPOSURE_STEPS = [25, 50, 100, 200, 500];

/**
 * The chart's percent axis: 0 to 100, stretched on a round step when a session's stock was worth
 * more than the equity (borrowed cash) or less than nothing (short positions).
 */
export function exposureTicks(shares: number[]): number[] {
  const low = Math.min(0, ...shares);
  const high = Math.max(100, ...shares);
  const step = EXPOSURE_STEPS.find((s) => (high - low) / s <= 6) ?? Math.ceil((high - low) / 600) * 100;
  const ticks: number[] = [];
  for (let i = Math.floor(low / step); i <= Math.ceil(high / step); i += 1) ticks.push(i * step);
  return ticks;
}

export function PortfolioExposurePanel({ runId }: { runId: string }) {
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);

  const query = useQuery({
    ...runExposureQuery(runId),
    enabled: Boolean(runId),
  });
  const data = query.data;

  const series = data?.series ?? [];

  const width = 760;
  const height = 150;
  const pad = { top: 12, right: 35, bottom: 22, left: 35 };
  const chartW = width - pad.left - pad.right;
  const chartH = height - pad.top - pad.bottom;

  const chartData = useMemo(() => {
    if (series.length < 2) return null;

    const scaleX = (i: number) => pad.left + (i / (series.length - 1)) * chartW;
    const ticks = exposureTicks(series.map((p) => p.long_pct));
    const low = ticks[0]!;
    const high = ticks[ticks.length - 1]!;
    const scaleY = (pct: number) => pad.top + chartH - ((pct - low) / (high - low)) * chartH;

    // Long Exposure area path
    let areaPath = `M ${scaleX(0)} ${scaleY(0)}`;
    series.forEach((p, i) => {
      areaPath += ` L ${scaleX(i)} ${scaleY(p.long_pct)}`;
    });
    areaPath += ` L ${scaleX(series.length - 1)} ${scaleY(0)} Z`;

    // Long line path
    let linePath = "";
    series.forEach((p, i) => {
      linePath += `${i === 0 ? "M" : "L"} ${scaleX(i)} ${scaleY(p.long_pct)} `;
    });

    return {
      ticks,
      scaleX,
      scaleY,
      areaPath,
      linePath,
    };
  }, [series, chartW, chartH, pad.left, pad.top]);

  const status = panelStatus(query, {
    what: "the portfolio exposure",
    empty: (answer) => (answer.series.length === 0 ? { text: "Daily exposure isn't available for this run." } : null),
  });
  if (!data || status.kind !== "ready") {
    return (
      <div className="rounded border border-line bg-surface p-3.5">
        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">Portfolio exposure</h3>
        <PanelState size="inline" className="mt-2" testId="exposure-state" status={status} />
      </div>
    );
  }

  const activePoint = hoverIndex !== null && series[hoverIndex] ? series[hoverIndex] : series[series.length - 1];

  return (
    <div className="rounded border border-line bg-surface p-3.5">
      {/* Header & KPI Row */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2.5">
        <div>
          <h3 className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">
            Portfolio exposure
          </h3>
          <p className="mt-0.5 text-[11px] text-ink-muted">
            The share of equity in stocks and in cash after each session's close.
          </p>
        </div>

        <div className="flex items-center gap-4 font-mono text-[11px]">
          <div>
            <span className="text-ink-faint">Avg Exposure: </span>
            <span className="font-semibold text-sky-400">{data.avg_long_pct == null ? "—" : `${data.avg_long_pct}%`}</span>
          </div>
          <div>
            <span className="text-ink-faint">Max Holdings: </span>
            <span className="font-semibold text-ink">{data.max_holdings == null ? "—" : `${data.max_holdings} pos`}</span>
          </div>
        </div>
      </div>

      {/* Interactive Cursor Details */}
      {activePoint ? (
        <div className="mt-2.5 flex items-center justify-between font-mono text-[10.5px] text-ink-muted">
          <div className="flex items-center gap-2">
            <span className="font-semibold text-ink">{formatDate(activePoint.date)}</span>
            <span>·</span>
            <span>Equity: {formatMoney(activePoint.equity)}</span>
          </div>
          <div className="flex items-center gap-3">
            <span className="text-sky-400 font-semibold">
              Long: {exposurePercent(activePoint.long_pct)} ({formatMoney(activePoint.long_value)})
            </span>
            <span className="text-emerald-400 font-semibold">
              Cash: {exposurePercent(activePoint.cash_pct)} ({formatMoney(activePoint.cash_value)})
            </span>
            <span>Holdings: {activePoint.holdings_count ?? "—"}</span>
          </div>
        </div>
      ) : null}

      {/* SVG Stacked Area Chart */}
      {chartData && series.length > 1 ? (
        <div className="relative mt-2">
          <svg
            viewBox={`0 0 ${width} ${height}`}
            className="w-full rounded border border-line/60 bg-surface-sunk overflow-hidden select-none"
            style={{ maxHeight: 150 }}
          >
            <defs>
              <linearGradient id="longExposureGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#0284c7" stopOpacity="0.45" />
                <stop offset="100%" stopColor="#0284c7" stopOpacity="0.05" />
              </linearGradient>
            </defs>

            {/* Gridlines */}
            {chartData.ticks.map((pct) => {
              const y = chartData.scaleY(pct);
              return (
                <g key={pct}>
                  <line
                    x1={pad.left}
                    y1={y}
                    x2={width - pad.right}
                    y2={y}
                    stroke="#27272a"
                    strokeWidth="1"
                    strokeDasharray="3 3"
                  />
                  <text
                    x={width - pad.right + 6}
                    y={y + 3.5}
                    fill="#71717a"
                    fontSize="9"
                    fontFamily="monospace"
                  >
                    {pct}%
                  </text>
                </g>
              );
            })}

            {/* Area & Line */}
            <path d={chartData.areaPath} fill="url(#longExposureGrad)" />
            <path
              d={chartData.linePath}
              fill="none"
              stroke="#38bdf8"
              strokeWidth="2"
              strokeLinecap="round"
            />

            {/* Interactive Hover Columns */}
            {series.map((p, i) => {
              const x = chartData.scaleX(i);
              const colW = chartW / (series.length || 1);
              return (
                <g
                  key={`${p.date}-${i}`}
                  onMouseEnter={() => setHoverIndex(i)}
                  className="cursor-pointer"
                >
                  <rect
                    x={x - colW / 2}
                    y={pad.top}
                    width={colW}
                    height={chartH}
                    fill="transparent"
                  />
                  {hoverIndex === i ? (
                    <g>
                      <line
                        x1={x}
                        y1={pad.top}
                        x2={x}
                        y2={pad.top + chartH}
                        stroke="#f43f5e"
                        strokeWidth="1"
                        strokeDasharray="2 2"
                      />
                      <circle
                        cx={x}
                        cy={chartData.scaleY(p.long_pct)}
                        r={3.5}
                        fill="#38bdf8"
                        stroke="#ffffff"
                        strokeWidth="1.5"
                      />
                    </g>
                  ) : null}
                </g>
              );
            })}
          </svg>
        </div>
      ) : null}
    </div>
  );
}
