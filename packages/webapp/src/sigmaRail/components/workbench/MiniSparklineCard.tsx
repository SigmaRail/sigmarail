import { formatMoney, formatPercent } from "../../lib/format";
/**
 * MiniSparklineCard — compact screener card with SVG price sparkline.
 *
 * Renders the batched weekly-close history alongside the screener row.
 * All KPI data comes from the parent RankedRow (no extra API calls).
 */
import type { ChartOrigin } from "../../routes";
import { TickerLink } from "../TickerLink";
import { useMemo, useState } from "react";
import type { ScreenSparklinePoint } from "../../api/screens";
import { BookmarkButton } from "./BookmarkButton";
import { cn } from "../../lib/utils";
import type { RankedRow } from "../../types";
import { PanelState } from "../PanelState";

interface MiniSparklineCardProps {
  row: RankedRow;
  rank: number;
  sparkline?: ScreenSparklinePoint[];
  sparklineLoading?: boolean;
  sparklineError?: string | null;
  onClick: () => void;
  /**
   * Show the ticker as a chart link carrying this date and origin (#473). A plain click runs
   * `onOpen` when given (the summary, #516), else the card's click; `title` replaces the link's hover text.
   */
  tickerLink?: { asOf?: string | null; from?: ChartOrigin | null; onOpen?: (ticker: string) => void; title?: string };
  /**
   * The price and the rating badge read fields the screen's query may not return (#1142). A field
   * it doesn't return leaves its spot empty, with this hint; one it returns with no value reads unknown.
   */
  absent?: { price?: string | null; rating?: string | null };
  /**
   * The backtest's (or the after-rules preview's) verdict for this stock on the session (#1197):
   * true says "Included", false says "Excluded" and dims the card, the words of the results
   * table's Included column. Absent or null, the card shows no mark, as in the Screener's grid.
   */
  verdict?: boolean | null;
  /** The card last opened in the quick look: marked, so the person sees where they were (#1197). */
  selected?: boolean;
}

/**
 * The empty spot of a field the query doesn't return. Its hint shows on hover, and on a tap or
 * focus as a line in the card, so a tablet can read it (#1197).
 */
function AbsentSlot({ hint, testId, className, onShow }: { hint: string; testId: string; className: string; onShow: (hint: string | null) => void }) {
  return (
    <button
      type="button"
      data-testid={testId}
      title={hint}
      aria-label={hint}
      className={cn("inline-block rounded border border-dashed border-line focus:outline-none focus-visible:ring-2 focus-visible:ring-accent", className)}
      onClick={(event) => {
        event.stopPropagation();
        onShow(hint);
      }}
      onFocus={() => onShow(hint)}
      onBlur={() => onShow(null)}
    />
  );
}

/**
 * Build a normalised SVG polyline `points` string from close prices.
 * Output fits a 200×56 viewBox.
 */
function buildSparkPoints(closes: number[], w = 200, h = 56): string {
  if (closes.length < 2) return "";
  const min = Math.min(...closes);
  const max = Math.max(...closes);
  const range = max - min || 1;
  const pad = 4; // px padding top/bottom
  return closes
    .map((v, i) => {
      const x = (i / (closes.length - 1)) * w;
      const y = pad + ((max - v) / range) * (h - pad * 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

export function MiniSparklineCard({
  row,
  rank,
  sparkline = [],
  sparklineLoading = false,
  sparklineError = null,
  onClick,
  tickerLink,
  absent,
  verdict = null,
  selected = false,
}: MiniSparklineCardProps) {
  const [shownHint, setShownHint] = useState<string | null>(null);
  const ticker = String(row.ticker ?? "");

  const closes = useMemo(() => {
    return sparkline.map((point) => Number(point.close)).filter((value) => Number.isFinite(value) && value > 0);
  }, [sparkline]);

  const sparkPoints = useMemo(() => buildSparkPoints(closes), [closes]);

  // Derived from sparkline: whether price is trending up over the period
  const sparkTrend = closes.length >= 2 ? closes[closes.length - 1] >= closes[0] : null;

  const rs = row.rs_rating != null ? Math.round(Number(row.rs_rating)) : null;
  const close = row.close != null ? Number(row.close) : null;
  const cagr = (row as Record<string, unknown>).fwd_cagr_2y_normal_pe != null
    ? Number((row as Record<string, unknown>).fwd_cagr_2y_normal_pe)
    : null;
  const valStatus = String((row as Record<string, unknown>).valuation_status ?? "");
  const stage = (row as Record<string, unknown>).stage_code;
  const stageNumber = typeof stage === "string" ? Number(stage[0]) : NaN;
  const companyName = String(row.company_name ?? ticker);

  const isUndervalued = valStatus.toLowerCase().includes("undervalued");
  const isOvervalued = valStatus.toLowerCase().includes("overvalued");

  const sparkColor = sparkTrend === true ? "#10b981" : sparkTrend === false ? "#f43f5e" : "#6366f1";

  return (
    <div
      onClick={onClick}
      data-testid="screen-card"
      data-verdict={verdict === true ? "included" : verdict === false ? "excluded" : undefined}
      data-selected={selected ? "true" : undefined}
      aria-current={selected ? "true" : undefined}
      className={cn(
        "group relative flex flex-col rounded-xl border border-line bg-surface hover:border-accent/50 hover:bg-surface-raised transition-all cursor-pointer overflow-hidden",
        selected && "border-accent ring-1 ring-accent",
      )}
    >
      {/* Header: rank + ticker + bookmark */}
      <div className="flex items-start justify-between px-3 pt-2.5 pb-1">
        <div className="flex items-center gap-2 min-w-0">
          <span className="text-[10px] text-ink-muted font-mono tabular-nums w-4 shrink-0">{rank}</span>
          <div className="min-w-0">
            <div className="flex items-center gap-1">
              {tickerLink ? (
                <TickerLink
                  ticker={ticker}
                  asOf={tickerLink.asOf}
                  from={tickerLink.from}
                  onOpen={tickerLink.onOpen ?? (() => onClick())}
                  title={tickerLink.title}
                  className="text-sm group-hover:underline"
                />
              ) : (
                <span className="font-bold text-sm text-accent group-hover:underline font-mono">{ticker}</span>
              )}
              {absent?.rating ? (
                <AbsentSlot testId="card-rating-absent" hint={absent.rating} className="h-4 w-5" onShow={setShownHint} />
              ) : absent && rs === null ? (
                <span data-testid="card-rating-unknown" className="text-[9px] text-ink-muted">unknown</span>
              ) : null}
              {rs !== null && !absent?.rating && (
                <span
                  className={cn(
                    "text-[9px] font-bold px-1 py-0.5 rounded",
                    rs >= 80 ? "bg-emerald-500/20 text-emerald-400" :
                    rs >= 70 ? "bg-sky-500/20 text-sky-400" :
                    "bg-surface-sunk text-ink-muted"
                  )}
                >
                  {rs}
                </span>
              )}
            </div>
            <p className="text-[10px] text-ink-muted truncate max-w-[120px] leading-tight">{companyName}</p>
          </div>
        </div>
        {verdict === true || verdict === false ? (
          // The verdict sits under the bookmark, on the name's line: at the grid's 180 px column
          // there is no room for it beside the ticker and the rating (#1197).
          <div className="flex shrink-0 flex-col items-end gap-0.5">
            <BookmarkButton ticker={ticker} />
            <span
              data-testid="card-verdict"
              className={cn(
                "rounded px-1.5 py-0.5 text-[10px] font-semibold leading-none",
                verdict ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400" : "bg-surface-sunk text-ink",
              )}
            >
              {verdict ? "Included" : "Excluded"}
            </span>
          </div>
        ) : (
          <BookmarkButton ticker={ticker} />
        )}
      </div>

      {/* The body: an excluded card dims here, keeping its header and verdict readable (#1197). */}
      <div data-testid="card-body" className={cn("flex flex-col", verdict === false && "opacity-50")}>
      {/* Sparkline */}
      <div className="px-0 py-0 bg-surface-sunk/40 mx-0">
        {sparklineLoading ? (
          <div className="flex h-14">
            <PanelState size="row" testId="sparkline-state" status={{ kind: "loading", what: "the price line" }} />
          </div>
        ) : sparkPoints ? (
          <svg viewBox="0 0 200 56" className="w-full h-14" preserveAspectRatio="none">
            {/* Gradient fill under the sparkline */}
            <defs>
              <linearGradient id={`spark-fill-${ticker}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={sparkColor} stopOpacity="0.25" />
                <stop offset="100%" stopColor={sparkColor} stopOpacity="0.02" />
              </linearGradient>
            </defs>
            {/* Filled area */}
            <polygon
              points={`${sparkPoints} 200,56 0,56`}
              fill={`url(#spark-fill-${ticker})`}
            />
            {/* Line */}
            <polyline
              points={sparkPoints}
              fill="none"
              stroke={sparkColor}
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
              vectorEffect="non-scaling-stroke"
            />
          </svg>
        ) : sparklineError ? (
          <div
            className="h-14 flex items-center justify-center text-[10px] text-danger"
            title={sparklineError}
          >
            Chart unavailable
          </div>
        ) : (
          <div className="h-14 flex items-center justify-center text-[10px] text-ink-muted">No price history</div>
        )}
      </div>

      {/* KPI Row */}
      <div className="flex items-center justify-between px-3 py-1.5 text-xs font-mono">
        {/* Price */}
        {absent?.price ? (
          <AbsentSlot testId="card-price-absent" hint={absent.price} className="h-4 w-12" onShow={setShownHint} />
        ) : absent && close === null ? (
          <span data-testid="card-price-unknown" className="text-ink-muted">unknown</span>
        ) : (
          <span className="font-bold text-ink">{formatMoney(close, { digits: 2 })}</span>
        )}

        {/* Stage badge */}
        <span className={cn(
          "text-[10px] font-bold",
          stageNumber === 2 ? "text-emerald-400" :
          stageNumber === 4 ? "text-rose-400" : "text-amber-400"
        )}>
          {typeof stage === "string" && stage.length > 0 ? stage : "—"}
        </span>

        {/* CAGR */}
        {cagr !== null ? (
          <span className={cn(
            "text-[10px] font-bold",
            cagr >= 20 ? "text-emerald-400" :
            cagr >= 0 ? "text-ink" :
            "text-rose-400"
          )}>
            {formatPercent(cagr / 100, { sign: "always" })}
          </span>
        ) : (
          <span className="text-[10px] text-ink-muted">—</span>
        )}
      </div>

      {/* Valuation Status Footer */}
      {valStatus && (
        <div className={cn(
          "px-3 py-1 text-[9.5px] font-bold border-t border-line",
          isUndervalued ? "bg-emerald-500/10 text-emerald-400" :
          isOvervalued ? "bg-rose-500/10 text-rose-400" :
          "bg-surface-sunk/50 text-ink-muted"
        )}>
          {valStatus}
        </div>
      )}
      </div>

      {shownHint ? (
        <p data-testid="card-absent-hint" role="status" className="px-3 pb-1.5 text-[10px] leading-snug text-ink">
          {shownHint}
        </p>
      ) : null}

      {/* Hover overlay: Chart ↗ button */}
      <div className="absolute inset-0 flex items-center justify-center bg-black/30 opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none">
        <span className="bg-accent text-white text-xs font-bold px-3 py-1.5 rounded-lg shadow-lg">
          Chart ↗
        </span>
      </div>
    </div>
  );
}
