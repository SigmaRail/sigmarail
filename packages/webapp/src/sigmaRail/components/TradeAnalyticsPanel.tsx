import { useMemo, useState } from "react";
import type { TradeAnalyticsResponse, TradeExcursionPoint } from "../types";
import { EXPECTANCY_LABEL, expectancyDefinition, expectancyWords } from "../lib/expectancyWords";
import { PanelState, type PanelStatus } from "./PanelState";
import { formatDuration, formatMoney, formatPercent, MISSING, parseLeanDuration, plural } from "../lib/format";

const SCATTER_W = 600;
const SCATTER_H = 220;
const PAD = { top: 16, right: 24, bottom: 32, left: 48 };

/** LEAN's "days.hours:minutes:seconds" as the page writes durations: "3.8 days" (#1003). */
function heldFor(duration: string | null | undefined): string {
  const seconds = parseLeanDuration(duration);
  return seconds == null ? MISSING : formatDuration({ seconds });
}

/** Account money in a card: whole dollars, signed (#1003). */
const gain = (v: number) => formatMoney(Math.abs(v), { sign: "always" });
const loss = (v: number) => formatMoney(-Math.abs(v), { sign: "always" });

/** A streak in words (#598): "63 won in a row", or not recorded when LEAN didn't record it. */
export function streakWords(count: number | null | undefined, outcome: "won" | "lost"): string {
  if (count == null) return `${outcome}: not recorded`;
  return `${count} ${outcome} in a row`;
}

export function TradeAnalyticsPanel({
  data,
  status,
}: {
  data: TradeAnalyticsResponse | undefined;
  /** The data's load state (#1000): loading, failed or refused shows here; empty is drawn below. */
  status?: PanelStatus;
}) {
  const [hoveredTrade, setHoveredTrade] = useState<TradeExcursionPoint | null>(null);

  const stats = data?.trade_statistics;
  const excursions = data?.excursions ?? [];

  const scatterGeometry = useMemo(() => {
    if (excursions.length === 0) return null;

    // Filter valid non-infinite numbers
    const valid = excursions.filter(
      (e) => !Number.isNaN(e.mae_pct) && !Number.isNaN(e.mfe_pct),
    );
    if (valid.length === 0) return null;

    const xs = valid.map((e) => Math.abs(e.mae_pct) * 100);
    const ys = valid.map((e) => Math.max(0, e.mfe_pct) * 100);

    const maxX = Math.max(5, Math.min(100, Math.max(...xs)));
    const maxY = Math.max(5, Math.min(100, Math.max(...ys)));

    const innerW = SCATTER_W - PAD.left - PAD.right;
    const innerH = SCATTER_H - PAD.top - PAD.bottom;

    const toX = (mae: number) => PAD.left + (Math.min(maxX, Math.abs(mae) * 100) / maxX) * innerW;
    const toY = (mfe: number) => PAD.top + (1 - Math.min(maxY, Math.max(0, mfe) * 100) / maxY) * innerH;

    return {
      valid,
      maxX,
      maxY,
      toX,
      toY,
    };
  }, [excursions]);

  if (status && status.kind !== "ready" && status.kind !== "empty") {
    return (
      <div className="mb-4 rounded border border-line bg-surface">
        <PanelState size="inline" testId="trade-analytics-state" status={status} />
      </div>
    );
  }

  if (!data || !stats) {
    // #1486: when the run has no statistics the served reason says why; the page writes none of its own.
    return (
      <div className="rounded border border-line bg-surface p-4 text-center text-[12px] text-ink-muted">
        {data?.reason || "Trade analytics unavailable for this run."}
      </div>
    );
  }

  return (
    <section className="mb-6 space-y-4">
      {/* Top Metrics Row */}
      <div data-testid="trade-analytics-cards" className="grid grid-cols-[repeat(auto-fill,minmax(9.5rem,1fr))] gap-2">
        <div className="rounded border border-line bg-surface px-3 py-2" title={expectancyDefinition(stats.expectancy)}>
          <div className="text-[10px] text-ink-muted">{EXPECTANCY_LABEL}</div>
          <div
            data-testid="expectancy-value"
            className={`mt-0.5 text-[14px] font-bold tabular-nums ${stats.expectancy < 0 ? "text-rose-400" : "text-emerald-400"}`}
          >
            {expectancyWords(stats.expectancy)}
          </div>
        </div>

        <div className="rounded border border-line bg-surface px-3 py-2">
          <div className="text-[10px] text-ink-muted">Average closed-trade win / loss, before fees</div>
          <div className="mt-0.5 text-[13px] font-semibold tabular-nums text-ink">
            <span className="text-emerald-400">{gain(stats.average_profit)}</span>
            <span className="text-ink-faint"> / </span>
            <span className="text-rose-400">{loss(stats.average_loss)}</span>
          </div>
        </div>

        <div className="rounded border border-line bg-surface px-3 py-2">
          <div className="text-[10px] text-ink-muted">Largest win / loss</div>
          <div className="mt-0.5 text-[13px] font-semibold tabular-nums text-ink">
            <span className="text-emerald-400">{gain(stats.largest_profit)}</span>
            <span className="text-ink-faint"> / </span>
            <span className="text-rose-400">{loss(stats.largest_loss)}</span>
          </div>
        </div>

        <div className="rounded border border-line bg-surface px-3 py-2">
          <div className="text-[10px] text-ink-muted">Average time held</div>
          <div className="mt-0.5 text-[13px] font-semibold text-ink">
            {heldFor(stats.average_trade_duration)}
          </div>
        </div>

        <div
          className="rounded border border-line bg-surface px-3 py-2"
          data-testid="trade-streaks"
          title="The most closed trades in a row that won, and that lost, in the order they closed. A sale that closes several purchase lots closes one trade per lot, so one sale can add several to a streak."
        >
          <div className="text-[10px] text-ink-muted">Longest streaks</div>
          <div className="mt-0.5 text-[13px] font-semibold tabular-nums text-ink">
            <span className="text-emerald-400">{streakWords(stats.max_consecutive_wins, "won")}</span>
            <span className="text-ink-faint"> · </span>
            <span className="text-rose-400">{streakWords(stats.max_consecutive_losses, "lost")}</span>
          </div>
        </div>

        <div className="rounded border border-line bg-surface px-3 py-2">
          <div className="text-[10px] text-ink-muted">Average worst / best while open</div>
          <div className="mt-0.5 text-[13px] font-semibold tabular-nums text-ink">
            <span className="text-rose-400">{loss(stats.average_mae)}</span>
            <span className="text-ink-faint"> / </span>
            <span className="text-emerald-400">{gain(stats.average_mfe)}</span>
          </div>
        </div>
      </div>

      {/* MAE / MFE Excursion Scatter Plot */}
      {scatterGeometry ? (
        <div className="rounded border border-line bg-surface p-3">
          <div className="flex items-center justify-between">
            <div>
              <h4 className="text-[11px] font-semibold uppercase tracking-wider text-ink">
                How far each trade went against you and for you
              </h4>
              <p className="text-[10px] text-ink-faint">
                For {plural(scatterGeometry.valid.length, "closed trade")}: the worst loss while open (across) against the best gain while open (up)
              </p>
            </div>
            {hoveredTrade ? (
              <div className="rounded border border-line bg-surface-sunk px-2.5 py-1 text-[11px] font-mono">
                <span className="font-bold text-ink">{hoveredTrade.symbol}</span> ·{" "}
                <span className={hoveredTrade.profit_loss >= 0 ? "text-emerald-400" : "text-rose-400"}>
                  {formatMoney(hoveredTrade.profit_loss, { digits: 2, sign: "always" })} ({formatPercent(hoveredTrade.return_pct, { sign: "always" })})
                </span>{" "}
                · worst {formatPercent(hoveredTrade.mae_pct, { sign: "always" })} · best {formatPercent(hoveredTrade.mfe_pct, { sign: "always" })}
              </div>
            ) : (
              <span className="text-[10px] text-ink-faint">Pick a trade dot to see it</span>
            )}
          </div>

          <div className="relative mt-2">
            <svg
              viewBox={`0 0 ${SCATTER_W} ${SCATTER_H}`}
              className="h-52 w-full rounded border border-line bg-surface-sunk"
            >
              {/* Grid Lines */}
              <line
                x1={PAD.left}
                y1={PAD.top}
                x2={PAD.left}
                y2={SCATTER_H - PAD.bottom}
                stroke="currentColor"
                className="text-line"
                strokeWidth="1"
              />
              <line
                x1={PAD.left}
                y1={SCATTER_H - PAD.bottom}
                x2={SCATTER_W - PAD.right}
                y2={SCATTER_H - PAD.bottom}
                stroke="currentColor"
                className="text-line"
                strokeWidth="1"
              />

              {/* Diagonal Equality Guide (MFE = MAE) */}
              <line
                x1={scatterGeometry.toX(0)}
                y1={scatterGeometry.toY(0)}
                x2={scatterGeometry.toX(Math.min(scatterGeometry.maxX, scatterGeometry.maxY))}
                y2={scatterGeometry.toY(Math.min(scatterGeometry.maxX, scatterGeometry.maxY))}
                stroke="currentColor"
                strokeDasharray="3 3"
                className="text-line-soft"
                strokeWidth="1"
              />

              {/* Axis Labels */}
              <text
                x={PAD.left + 4}
                y={PAD.top + 10}
                className="fill-ink-faint"
                fontSize="9"
                fontFamily="ui-monospace, monospace"
              >
                Best gain while open, up to {formatPercent(scatterGeometry.maxY / 100, { digits: 0 })}
              </text>
              <text
                x={SCATTER_W - PAD.right}
                y={SCATTER_H - PAD.bottom - 4}
                textAnchor="end"
                className="fill-ink-faint"
                fontSize="9"
                fontFamily="ui-monospace, monospace"
              >
                Worst loss while open, up to {formatPercent(scatterGeometry.maxX / 100, { digits: 0 })}
              </text>
              <text
                x={PAD.left}
                y={SCATTER_H - 12}
                className="fill-ink-faint"
                fontSize="9"
                fontFamily="ui-monospace, monospace"
              >
                0%
              </text>

              {/* Data Points */}
              {scatterGeometry.valid.map((t, idx) => {
                const cx = scatterGeometry.toX(t.mae_pct);
                const cy = scatterGeometry.toY(t.mfe_pct);
                const isHovered = hoveredTrade?.id === t.id;
                return (
                  <circle
                    key={t.id || idx}
                    cx={cx}
                    cy={cy}
                    r={isHovered ? 5 : 3}
                    className={`cursor-pointer transition-all ${
                      t.is_win
                        ? "fill-emerald-400/80 stroke-emerald-600 hover:fill-emerald-300"
                        : "fill-rose-400/80 stroke-rose-600 hover:fill-rose-300"
                    }`}
                    strokeWidth={isHovered ? 2 : 0.5}
                    onMouseEnter={() => setHoveredTrade(t)}
                    onClick={() => setHoveredTrade(t)}
                    onMouseLeave={() => setHoveredTrade(null)}
                  />
                );
              })}
            </svg>
          </div>
        </div>
      ) : null}
    </section>
  );
}
