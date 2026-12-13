import { formatNumber, formatPercent } from "../../lib/format";
/**
 * The selected ticker's price with the screen's membership history below it, on one time
 * scale (issue #240): one chart for the Screener and the strategy Universe tab.
 *
 * It is `StockChartEngine` (TradingView lightweight-charts) with two extra panes, the member
 * count and the 100% stacked sector mix, from the range summary the caller already loads. The
 * caller's range controls drive the visible dates; panes and the chart height stay resizable.
 * Display only: prices come from the existing ticker-candles query, and the daily moving
 * averages are the stored ones the ticker's chart page draws (#1088), from the data query.
 */

import { useCallback, useMemo, useRef, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Button } from "@sb/webapp-core/components/ui/button";
import { fetchTickerCandles } from "../../api/backtests";
import { fetchDailyMovingAverages, type DailyMovingAverageRow } from "../../api/dailyMovingAverages";
import { ownChartHeight } from "../../lib/chartHeight";
import type { ChartCandlePoint, UniverseRangeSummary } from "../../types";
import { compareSectorNames, sectorColor } from "./sectorColors";
import { StockChartEngine, type ChartExtraPane } from "./StockChartEngine";

/** Where the chart keeps its height; a loading chart holds the same space (#548). */
export const PRICE_CHART_HEIGHT_KEY = "sigmarail.membershipPriceChart.height";

/** Calendar days of history loaded before the window, so the moving averages start filled. */
const LOOKBACK_DAYS = 400;
const MEMBERS_COLOR = "#64748b";

function shiftDate(isoDate: string, days: number): string {
  const date = new Date(`${isoDate}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

/**
 * Two decimals, rounded as the chart page's server rounds them (Python's `round(x, 2)`): from
 * the stored binary value, so 228.065 (stored just below) gives 228.06, and an exact half, such
 * as 1.125, goes to the even cent.
 */
export function cents(value: number | null): number | null {
  if (value === null) return null;
  const scaled = value * 100;
  const floor = Math.floor(scaled);
  if (scaled - floor === 0.5 && Number.isInteger(value * 8)) return (floor % 2 === 0 ? floor : floor + 1) / 100;
  return Number(value.toFixed(2));
}

/**
 * The candles with each day's stored daily averages (#1088): `sma10d`, `ema21d`, `sma50d` and
 * `sma200d` become the `sma10`, `ema21`, `sma50` and `sma200` fields the chart draws its daily
 * lines from. A day without a stored value carries none, so no line is drawn there.
 */
export function withDailyAverages(
  candles: ChartCandlePoint[],
  averages: DailyMovingAverageRow[] | null,
): ChartCandlePoint[] {
  const byDate = new Map((averages ?? []).map((row) => [row.date, row]));
  return candles.map((candle) => {
    const row = byDate.get(candle.time);
    return {
      ...candle,
      sma10: cents(row?.sma10d ?? null),
      ema21: cents(row?.ema21d ?? null),
      sma50: cents(row?.sma50d ?? null),
      sma200: cents(row?.sma200d ?? null),
    };
  });
}

/** The member-count pane and the stacked sector-share pane for a range summary. */
export function membershipPanes(summary: Pick<UniverseRangeSummary, "dates" | "member_counts" | "sector_counts">): {
  panes: ChartExtraPane[];
  sectors: string[];
} {
  const dates = summary.dates ?? [];
  const members: ChartExtraPane = {
    key: "members",
    stretch: 0.16,
    // #255: room above the line for the top scale label; the value is in the readout, not a box.
    margins: { top: 0.22, bottom: 0.12 },
    series: [{
      key: "members",
      kind: "line",
      title: "Members",
      showValue: false,
      integer: true,
      color: MEMBERS_COLOR,
      data: dates.map((time, i) => ({ time, value: summary.member_counts?.[i] ?? 0 })),
    }],
  };
  const counts = summary.sector_counts ?? [];
  const sectors = [...new Set(counts.map((row) => row.sector))].sort(compareSectorNames);
  if (!sectors.length || dates.length === 0) return { panes: [members], sectors: [] };

  const byDate = new Map<string, Map<string, number>>();
  for (const row of counts) {
    const bySector = byDate.get(row.date) ?? new Map<string, number>();
    bySector.set(row.sector, (bySector.get(row.sector) ?? 0) + row.count);
    byDate.set(row.date, bySector);
  }
  // Each sector's area is drawn from the pane's bottom up to its cumulative share, largest
  // first, so every later (smaller) area covers the part of the earlier one below it.
  const cumulative = sectors.map(() => [] as Array<{ time: string; value: number }>);
  for (const time of dates) {
    const bySector = byDate.get(time);
    const total = bySector ? [...bySector.values()].reduce((sum, n) => sum + n, 0) : 0;
    let running = 0;
    sectors.forEach((sector, i) => {
      running += total > 0 ? ((bySector?.get(sector) ?? 0) / total) * 100 : 0;
      cumulative[i]!.push({ time, value: total > 0 ? running : 0 });
    });
  }
  const mix: ChartExtraPane = {
    key: "sector-mix",
    stretch: 0.22,
    margins: { top: 0.04, bottom: 0.02 },
    series: sectors
      .map((sector, i) => ({
        key: `sector-${sector}`,
        kind: "area" as const,
        color: sectorColor(sector).hex,
        data: cumulative[i]!,
        // The pane's own right scale, which shows its labels (a custom id is an unlabelled overlay).
        range: { min: 0, max: 100 },
        percent: true,
        showValue: false,
      }))
      .reverse(),
  };
  return { panes: [members, mix], sectors };
}

export type MembershipReadout = {
  date: string;
  members: number;
  /** Each sector's share of that date's members, largest first. */
  shares: Array<{ sector: string; share: number }>;
};

/** Members and sector shares on the summary date at or before ``date`` (the latest by default). */
export function membershipReadout(
  summary: Pick<UniverseRangeSummary, "dates" | "member_counts" | "sector_counts">,
  date?: string | null,
): MembershipReadout | null {
  const dates = summary.dates ?? [];
  let index = dates.length - 1;
  if (date) {
    while (index >= 0 && dates[index]! > date) index -= 1;
  }
  if (index < 0) return null;
  const day = dates[index]!;
  const counts = (summary.sector_counts ?? []).filter((row) => row.date === day);
  const total = counts.reduce((sum, row) => sum + row.count, 0);
  const shares = counts
    .map((row) => ({ sector: row.sector, share: total > 0 ? (row.count / total) * 100 : 0 }))
    .sort((a, b) => b.share - a.share || a.sector.localeCompare(b.sector));
  return { date: day, members: summary.member_counts?.[index] ?? total, shares };
}

/** Sectors named in the readout line before "+N more". */
const READOUT_SECTORS = 3;

export function MembershipPriceChart({
  ticker,
  summary,
  window: range,
  onPickDate,
  onOpenTicker,
  markDate,
}: {
  ticker: string;
  summary: UniverseRangeSummary;
  /** The date the results list and sector summary are for; marked on the chart (#255). */
  markDate?: string | null;
  /** The dates the range controls chose; the chart shows exactly these. */
  window: { from: string; to: string };
  onPickDate?: (date: string) => void;
  /** Opens the full stock review for the charted ticker. */
  onOpenTicker?: (ticker: string) => void;
}) {
  const startDate = useMemo(() => shiftDate(range.from, -LOOKBACK_DAYS), [range.from]);
  const candlesQuery = useQuery({
    queryKey: ["membership-price-candles-averages", ticker, startDate, range.to],
    // The averages load alongside the prices; if they can't load, the prices draw without them.
    queryFn: async () => {
      const [prices, averages] = await Promise.all([
        fetchTickerCandles(ticker, startDate, range.to),
        fetchDailyMovingAverages(ticker, startDate, range.to).catch(() => null),
      ]);
      return { ...prices, averages };
    },
    enabled: Boolean(ticker && range.from && range.to),
    staleTime: 5 * 60_000,
    // The chart stays mounted while the next ticker or window loads, so its zoom, pan and
    // pane sizes carry over instead of resetting (#240 review).
    placeholderData: keepPreviousData,
  });
  const shownTicker = candlesQuery.isPlaceholderData ? (candlesQuery.data?.ticker ?? ticker) : ticker;
  const candles = useMemo<ChartCandlePoint[]>(
    () =>
      withDailyAverages((candlesQuery.data?.candles ?? []).map((candle) => ({
        time: candle.date,
        open: candle.open,
        high: candle.high,
        low: candle.low,
        close: candle.close,
        volume: candle.volume,
        is_future: candle.date > range.to,
      })), candlesQuery.data?.averages ?? null),
    [candlesQuery.data?.candles, candlesQuery.data?.averages, range.to],
  );
  const { panes, sectors } = useMemo(() => membershipPanes(summary), [summary]);
  const visibleRange = useMemo(() => ({ from: range.from, to: range.to }), [range.from, range.to]);
  // A stable handler: the engine rebuilds its chart when its click handler changes.
  const pickRef = useRef(onPickDate);
  pickRef.current = onPickDate;
  const selectDate = useCallback((date: string) => pickRef.current?.(date), []);
  const [hoverDate, setHoverDate] = useState<string | null>(null);
  const readout = useMemo(() => membershipReadout(summary, hoverDate), [summary, hoverDate]);
  const [legendOpen, setLegendOpen] = useState(false);

  return (
    <div className="min-w-0 space-y-1.5" data-testid="membership-price-chart">
      <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[10px] text-ink-muted">
        <span>
          <span className="font-semibold text-ink">{ticker}</span>
          <span className="hidden sm:inline"> price · members · sector mix (100% stacked)</span>
          {candlesQuery.isPlaceholderData ? <span className="text-ink-faint"> · loading {ticker}…</span> : null}
        </span>
        {onOpenTicker ? (
          <Button type="button" variant="outline" size="sm" className="h-7 px-2 text-[10px]"
            onClick={() => onOpenTicker(ticker)}>
            Stock review
          </Button>
        ) : null}
      </div>
      {candlesQuery.isError ? (
        <p role="alert" className="font-mono text-[10px] text-danger">
          {candlesQuery.error instanceof Error ? candlesQuery.error.message : "Unable to load prices."}
        </p>
      ) : candlesQuery.isLoading ? (
        // Holds the chart's space while it loads, so what sits below doesn't move when it arrives (#548).
        <div data-testid="membership-price-reserve" style={{ height: ownChartHeight(PRICE_CHART_HEIGHT_KEY) }}>
          <p className="font-mono text-[10px] text-ink-faint">Loading {ticker} prices…</p>
        </div>
      ) : candles.length === 0 ? (
        <p className="font-mono text-[10px] text-ink-faint">No prices found for {ticker}.</p>
      ) : (
        <StockChartEngine
          ticker={shownTicker}
          heightStorageKey={PRICE_CHART_HEIGHT_KEY}
          compact
          onHoverDate={setHoverDate}
          candles={candles}
          screenAsOfDate={markDate || range.to}
          inspectedDate={markDate || range.to}
          onSelectDate={selectDate}
          revealFuture={false}
          extraPanes={panes}
          visibleRange={visibleRange}
          className="min-h-0 w-full"
        />
      )}
      {/* #255: one readout line under the crosshair (or the latest date), not a 13-item legend. */}
      {readout ? (
        <p data-testid="membership-readout" className="break-words font-mono text-[10px] text-ink-muted">
          <span className="text-ink">{readout.date}</span>
          {" · "}
          <span style={{ color: MEMBERS_COLOR }}>members {formatNumber(readout.members)}</span>
          {readout.shares.slice(0, READOUT_SECTORS).map(({ sector, share }) => (
            <span key={sector}>
              {" · "}
              <span className="mr-0.5 inline-block h-1.5 w-1.5 rounded-full align-middle"
                style={{ backgroundColor: sectorColor(sector).hex }} />
              {sector} {formatPercent(share / 100, { digits: 0 })}
            </span>
          ))}
          {readout.shares.length > READOUT_SECTORS ? ` · +${readout.shares.length - READOUT_SECTORS} more` : ""}
        </p>
      ) : null}
      <div className="flex flex-wrap items-center justify-between gap-2 text-[9px] text-ink-muted">
        {sectors.length ? (
          <button type="button" className="underline-offset-2 hover:underline" aria-expanded={legendOpen}
            onClick={() => setLegendOpen((open) => !open)}>
            {legendOpen ? "Hide" : "Show"} sector colours ({sectors.length})
          </button>
        ) : <span />}
        <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer" className="hover:underline">
          Charts by TradingView
        </a>
      </div>
      {legendOpen ? (
        <div className="flex flex-wrap gap-x-3 gap-y-1 text-[9px] text-ink-muted" aria-label="Sector colours">
          {sectors.map((sector) => (
            <span key={sector} className="inline-flex items-center gap-1">
              <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: sectorColor(sector).hex }} />
              {sector}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  );
}
