/**
 * The selected ticker's price with the screen's membership history below it, on one time
 * scale (issue #240): one chart for the Screener and the strategy Universe tab.
 *
 * It is `StockChartEngine` (TradingView lightweight-charts) with two extra panes, the member
 * count and the 100% stacked sector mix, from the range summary the caller already loads. The
 * caller's range controls drive the visible dates; panes and the chart height stay resizable.
 * Display only: prices come from the existing ticker-candles query.
 */

import { useCallback, useMemo, useRef } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Button } from "@sb/webapp-core/components/ui/button";
import { fetchTickerCandles } from "../../api/backtests";
import type { ChartCandlePoint, UniverseRangeSummary } from "../../types";
import { compareSectorNames, sectorColor } from "./sectorColors";
import { StockChartEngine, type ChartExtraPane } from "./StockChartEngine";

/** Calendar days of history loaded before the window, so the moving averages start filled. */
const LOOKBACK_DAYS = 400;
const MEMBERS_COLOR = "#64748b";

function shiftDate(isoDate: string, days: number): string {
  const date = new Date(`${isoDate}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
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
    series: [{
      key: "members",
      kind: "line",
      title: "Members",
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
    series: sectors
      .map((sector, i) => ({
        key: `sector-${sector}`,
        kind: "area" as const,
        color: sectorColor(sector).hex,
        data: cumulative[i]!,
        priceScaleId: "sector-share",
        range: { min: 0, max: 100 },
      }))
      .reverse(),
  };
  return { panes: [members, mix], sectors };
}

export function MembershipPriceChart({
  ticker,
  summary,
  window: range,
  onPickDate,
  onOpenTicker,
}: {
  ticker: string;
  summary: UniverseRangeSummary;
  /** The dates the range controls chose; the chart shows exactly these. */
  window: { from: string; to: string };
  onPickDate?: (date: string) => void;
  /** Opens the full stock review for the charted ticker. */
  onOpenTicker?: (ticker: string) => void;
}) {
  const startDate = useMemo(() => shiftDate(range.from, -LOOKBACK_DAYS), [range.from]);
  const candlesQuery = useQuery({
    queryKey: ["membership-price-candles", ticker, startDate, range.to],
    queryFn: () => fetchTickerCandles(ticker, startDate, range.to),
    enabled: Boolean(ticker && range.from && range.to),
    staleTime: 5 * 60_000,
    // The chart stays mounted while the next ticker or window loads, so its zoom, pan and
    // pane sizes carry over instead of resetting (#240 review).
    placeholderData: keepPreviousData,
  });
  const shownTicker = candlesQuery.isPlaceholderData ? (candlesQuery.data?.ticker ?? ticker) : ticker;
  const candles = useMemo<ChartCandlePoint[]>(
    () =>
      (candlesQuery.data?.candles ?? []).map((candle) => ({
        time: candle.date,
        open: candle.open,
        high: candle.high,
        low: candle.low,
        close: candle.close,
        volume: candle.volume,
        is_future: candle.date > range.to,
      })),
    [candlesQuery.data?.candles, range.to],
  );
  const { panes, sectors } = useMemo(() => membershipPanes(summary), [summary]);
  const visibleRange = useMemo(() => ({ from: range.from, to: range.to }), [range.from, range.to]);
  // A stable handler: the engine rebuilds its chart when its click handler changes.
  const pickRef = useRef(onPickDate);
  pickRef.current = onPickDate;
  const selectDate = useCallback((date: string) => pickRef.current?.(date), []);

  return (
    <div className="min-w-0 space-y-1.5" data-testid="membership-price-chart">
      <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[10px] text-ink-muted">
        <span>
          <span className="font-semibold text-ink">{ticker}</span> price · members · sector mix (100% stacked)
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
        <p className="font-mono text-[10px] text-ink-faint">Loading {ticker} prices…</p>
      ) : candles.length === 0 ? (
        <p className="font-mono text-[10px] text-ink-faint">No prices found for {ticker}.</p>
      ) : (
        <StockChartEngine
          ticker={shownTicker}
          heightStorageKey="sigmarail.membershipPriceChart.height"
          candles={candles}
          screenAsOfDate={range.to}
          inspectedDate={range.to}
          onSelectDate={selectDate}
          revealFuture={false}
          extraPanes={panes}
          visibleRange={visibleRange}
          className="min-h-0 w-full"
        />
      )}
      <div className="flex flex-wrap gap-x-3 gap-y-1 text-[9px] text-ink-muted" aria-label="Chart legend">
        <span className="inline-flex items-center gap-1">
          <span className="h-0.5 w-3" style={{ backgroundColor: MEMBERS_COLOR }} />
          Members
        </span>
        {sectors.map((sector) => (
          <span key={sector} className="inline-flex items-center gap-1">
            <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: sectorColor(sector).hex }} />
            {sector}
          </span>
        ))}
      </div>
    </div>
  );
}
