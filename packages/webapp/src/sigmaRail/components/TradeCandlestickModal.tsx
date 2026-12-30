import { IdBadge } from "./IdBadge";
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { fetchTickerCandles } from "../api/backtests";
import {
  barsInRun,
  barsOnBasis,
  CAMPAIGN_FILL_COLORS,
  campaignForSymbol,
  campaignHoldingSignRuns,
  campaignGainByBar,
  campaignMarkSeries,
  campaignPerformance,
  campaignShareTotals,
  sameSharesOnBars,
  splitPriceFactor,
  tickerKey,
  tradeEntryFor,
} from "../lib/campaignFills";
import type { ClosedTradeItem, StrategyDecisionEvent } from "../types";
import { CopyIdBadge } from "./CopyIdBadge";
import { Button } from "@sb/webapp-core/components/ui/button";
import { StockIntrospectionPanel } from "./workbench/StockIntrospectionPanel";
import {
  Table as WorkspaceTable,
  TableBody as WorkspaceTableBody,
  TableCell as WorkspaceTableCell,
  TableFooter as WorkspaceTableFooter,
  TableHead as WorkspaceTableHead,
  TableHeader as WorkspaceTableHeader,
  TableRow as WorkspaceTableRow,
} from "@sb/webapp-core/components/ui/table";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@sb/webapp-core/components/ui/dialog";
import { runClosedTradesQuery, runTickerOrdersQuery } from "../lib/runDetailQueries";
import { BEST_WHILE_OPEN, LAST_CLOSE_HOVER, WORST_WHILE_OPEN } from "../lib/measures";
import { TradeDecisions, addDays, type TradeEntryRead } from "./workbench/TradeDecisions";
import { TryAgainButton } from "./TryAgainButton";
import { axisSpanDays, formatAxisDate, formatDate, formatDuration, formatMoney, formatNumber, formatPercent, MISSING, parseLeanDuration } from "../lib/format";
import {
  fillsSplitNote,
  LOTS_NOT_LOADED_BOX,
  NO_SPLIT_RECORD_BOX,
  partShareNoPriceBox,
  partSharePaidWords,
  restatedLotWords,
  shareCount,
  sharesWords,
  SHARES_NOT_MATCHED_BOX,
} from "../lib/splitWords";

/** A trade's money, signed as in the trade log: "+$600.00", "−$6,000.00" (#1003). */
function formatCurrency(val: number | null | undefined): string {
  return formatMoney(val, { digits: 2, sign: "always" });
}

/** A return, signed, one decimal (#1003). */
function formatPct(val: number | null | undefined): string {
  return formatPercent(val, { sign: "always" });
}

/** Beneath a chart that draws the campaign's average line. The words are agreed in #1547. */
const AVERAGE_LINE_NOTE = "The blue dashed line is the average price of every buy up to each day.";

const atPrice = (v: number | null | undefined) => formatMoney(v, { digits: 2 });

/** The colour of a gain or loss; neutral when it isn't known. */
const gainColour = (v: number | null | undefined) => (v == null ? "text-ink-muted" : v >= 0 ? "text-accent" : "text-danger");

/**
 * What sits beneath an open lot's last close: which session the close is from, or the served
 * reason the lot has none. A close with no recorded date claims no session.
 */
export function openLastCloseNote(trade: ClosedTradeItem): string | null {
  if (trade.current_price == null) return trade.current_price_reason ?? null;
  if (trade.current_price_on_last_session === true) return "close on the run's last session";
  if (trade.current_price_on_last_session === false && trade.current_price_session) {
    return `close on ${formatDate(trade.current_price_session)}, the last the run recorded`;
  }
  return LAST_CLOSE_HOVER;
}
const shares = sharesWords;

/**
 * Whether any open lot of the symbol, among the run's open lots, has no gain: one unknown lot
 * makes the whole campaign's open part unknown, whichever lot the chart was opened from (#1494).
 */
export function symbolHasUnknownOpenLot(openLots: ClosedTradeItem[], symbol: string): boolean {
  const key = tickerKey(symbol);
  return openLots.some((lot) => tickerKey(lot.symbol) === key && lot.profit_loss == null);
}

/** Beneath the campaign box when it isn't priced. The words are agreed in #1494. */
export function campaignNotPricedWords(symbol: string): string {
  return `Not every open lot of ${symbol} can be priced, so this box doesn't show the campaign's shares left, average buy price, sales, gains or total. The Open lots table gives each lot's reason.`;
}

/** Beneath the campaign box when the ticker's orders were cut short. The words are agreed in #1569. */
export function campaignOrdersCutShortWords(symbol: string): string {
  return `This window can't read all of this run's orders for ${symbol}, so this box doesn't show the campaign's share counts, average buy price, sales, gains or total.`;
}

/** LEAN's "days.hours:minutes:seconds" as the page writes durations (#1003). */
function heldFor(duration: string | null | undefined): string | null {
  const seconds = parseLeanDuration(duration);
  return seconds == null ? null : formatDuration({ seconds });
}

function candleIndexOnOrAfter(
  candles: Array<{ date: string }>,
  date: string,
): number {
  const exact = candles.findIndex((c) => c.date === date);
  if (exact >= 0) return exact;
  return candles.findIndex((c) => c.date >= date);
}

function candleIndexOnOrBefore(
  candles: Array<{ date: string }>,
  date: string,
): number {
  for (let i = candles.length - 1; i >= 0; i--) {
    if (candles[i]!.date <= date) return i;
  }
  return -1;
}

export function TradeCandlestickModal({
  trade,
  runId,
  runLastSession = null,
  decisionEvents = [],
  strategyHash,
  v3 = false,
  onClose,
}: {
  trade: ClosedTradeItem;
  runId?: string | null;
  /** The run's last session, as its report gives it: no bar after it has a gain (#1593). */
  runLastSession?: string | null;
  decisionEvents?: StrategyDecisionEvent[];
  strategyHash?: string | null;
  /** A version 3 run: its decisions are read from the run's record (#1212), not day snapshots. */
  v3?: boolean;
  onClose: () => void;
}) {
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);

  const isOpen = trade.status === "OPEN" || !trade.exit_time;
  const entryDate = trade.entry_time.slice(0, 10);
  const cost = Math.abs(trade.quantity) * trade.entry_price;
  const exitDate = trade.exit_time ? trade.exit_time.slice(0, 10) : addDays(entryDate, 20);
  // An open lot's price is its last close or nothing: never its entry price (#1494).
  const currentOrExitPrice: number | null = isOpen
    ? trade.current_price ?? null
    : trade.exit_price ?? trade.entry_price;

  const ordersQuery = useQuery({
    ...runTickerOrdersQuery(runId ?? "", tickerKey(trade.symbol)),
    enabled: Boolean(runId),
  });
  // Even the ticker's own orders were cut short: the fills read are real, but nothing is added up
  // from them, and the campaign's end isn't known (#1569).
  const ordersCutShort = ordersQuery.data?.truncated === true;
  // The run's every open lot, not the rows the table is showing, and the splits it recorded: the
  // run page has loaded them under this same key, so opening the chart asks for nothing new.
  const openLotsQuery = useQuery({
    ...runClosedTradesQuery(runId ?? ""),
    enabled: Boolean(runId),
  });
  const runOpenLots = openLotsQuery.data?.open_trades;
  // Null until they are read, and when the run has no record of splits: unknown, not none (#1499).
  const recordedSplits = openLotsQuery.data?.splits;
  const symbolSplits = useMemo(
    () => (recordedSplits == null ? null : recordedSplits[tickerKey(trade.symbol)] ?? []),
    [recordedSplits, trade.symbol],
  );
  const symbolCampaign = useMemo(() => {
    const read = campaignForSymbol(ordersQuery.data?.orders ?? [], trade.symbol, symbolSplits);
    return ordersCutShort ? { ...read, splits: [], basisKnown: false } : read;
  }, [ordersQuery.data?.orders, ordersCutShort, trade.symbol, symbolSplits]);
  const { fills, partShares } = symbolCampaign;
  // The fills table in date order, each split before the fills of its own session.
  const fillRows = useMemo(
    () =>
      [
        ...symbolCampaign.splits.map((split) => ({ date: split.date, split, fill: null })),
        ...symbolCampaign.fills.map((fill) => ({ date: fill.date, split: null, fill })),
      ].sort((a, b) => a.date.localeCompare(b.date) || Number(b.split != null) - Number(a.split != null)),
    [symbolCampaign],
  );
  const paidOutShares = symbolCampaign.splits.reduce((sum, split) => sum + (split.partShare?.shares ?? 0), 0);
  const restatedNote = isOpen ? restatedLotWords(trade) : null;
  // Until the run's lots and splits are read, why the box isn't priced isn't known either.
  const basisReason =
    openLotsQuery.data == null
      ? null
      : symbolSplits == null
        ? NO_SPLIT_RECORD_BOX
        : symbolCampaign.unpricedPartShare
          ? partShareNoPriceBox(symbolCampaign.unpricedPartShare)
          : SHARES_NOT_MATCHED_BOX;
  // A request that failed is not one still running: it says so, and can be asked again.
  const lotsNotLoaded = openLotsQuery.isError && openLotsQuery.data == null;
  // The trade the opened row belongs to, by its first buy; one cause when that can't be told (#1559).
  const ordersNotLoaded = ordersQuery.isError && ordersQuery.data == null;
  const tradeEntry: TradeEntryRead =
    ordersNotLoaded || lotsNotLoaded
      ? { gap: "not_loaded" }
      : ordersQuery.data == null || openLotsQuery.data == null
        ? null
        : ordersCutShort
          ? { gap: "orders_cut_short" }
          : tradeEntryFor(symbolCampaign, trade);
  const retryTradeEntry = () => {
    if (ordersNotLoaded) void ordersQuery.refetch();
    if (lotsNotLoaded) void openLotsQuery.refetch();
  };
  // Fills that can't be put on one share basis have no share totals, average buy price or gains (#1499).
  const basisUnknown = !symbolCampaign.basisKnown;
  const shareTotals = useMemo(() => campaignShareTotals(fills, partShares), [fills, partShares]);
  // Whether shares are held at the end of the run, whichever of the campaign's rows was opened (#1593).
  const heldAtEnd = isOpen || shareTotals.remaining > 0;
  const unknownOpenLot = heldAtEnd && ((isOpen && trade.profit_loss == null) || symbolHasUnknownOpenLot(runOpenLots ?? [], trade.symbol));
  // The campaign box values every share the symbol still holds, so it is priced only when every
  // open lot of the symbol is known to be; until the lots are read, that isn't known.
  // Nor is any campaign priced whose fills can't be put on one share basis.
  const campaignNotPriced = (heldAtEnd && (unknownOpenLot || runOpenLots == null)) || basisUnknown;
  // The lot whose recorded close values the shares held: the one opened, or from a closed trade
  // any of the symbol's, which all have the same close. Null when none has one.
  const markLot = isOpen
    ? trade
    : heldAtEnd
      ? (runOpenLots ?? []).find((lot) => tickerKey(lot.symbol) === tickerKey(trade.symbol) && lot.current_price != null) ?? null
      : null;
  const markPrice = markLot?.current_price ?? null;

  const fillDates = fills.map((f) => f.date);
  const campaignStart = fillDates[0] && fillDates[0] < entryDate ? fillDates[0] : entryDate;
  // Of orders cut short, the last one read isn't the campaign's last: the trade's own end stands in for it.
  const campaignEnd =
    fillDates.length > 0 && !ordersCutShort
      ? fillDates.reduce((a, b) => (a > b ? a : b), fillDates[0]!)
      : exitDate;
  const latestBound = campaignEnd > exitDate ? campaignEnd : exitDate;
  const startWindow = addDays(campaignStart, -25);
  // The run's last session, from the lot whose close was recorded on it, or the run's report.
  const closedOnLastSession = markLot?.current_price_on_last_session === true;
  const lastSession = (closedOnLastSession ? markLot?.current_price_session : null) ?? runLastSession;
  // While the run lists an open lot of the symbol, the chart reaches its last session, whichever
  // row was opened, so the header's gain is on a bar (#1603).
  const listedOpen = isOpen || (runOpenLots ?? []).some((lot) => tickerKey(lot.symbol) === tickerKey(trade.symbol));
  const usualEnd = addDays(latestBound, 15);
  const endWindow = listedOpen && lastSession && lastSession > usualEnd ? lastSession : usualEnd;

  const candlesQuery = useQuery({
    queryKey: ["candles", trade.symbol, startWindow, endWindow],
    queryFn: () => fetchTickerCandles(trade.symbol, startWindow, endWindow),
  });

  // The bars, the fills and the trade's own prices are drawn in one kind of share: the campaign's,
  // or with no fills the trade's own. When that isn't known each stays as it traded (#1499).
  const basisDay = fills.length > 0 ? symbolCampaign.basisDay : isOpen ? null : exitDate;
  const basisSplits = basisUnknown ? null : symbolSplits;
  const basisFrom = fillDates[0] ?? entryDate;
  const basisTo = markLot?.current_price_session ?? (fills.length > 0 ? campaignEnd : isOpen ? entryDate : exitDate);
  const { bars: candles, onBasis: barsKnown } = useMemo(
    () => barsOnBasis(candlesQuery.data?.candles ?? [], { from: basisFrom, to: basisTo, through: basisDay, splits: basisSplits }),
    [candlesQuery.data?.candles, basisFrom, basisTo, basisDay, basisSplits],
  );
  // Bars after the run's last session stay on the chart and value nothing. When neither a lot nor
  // the report names that session, the run is only known to reach `basisTo` (#1593).
  const runEnd = lastSession ?? basisTo;
  const runBars = useMemo(
    () => barsInRun(candles, runEnd, closedOnLastSession ? markPrice : null),
    [candles, runEnd, closedOnLastSession, markPrice],
  );
  const chartFills = useMemo(
    () => fills.map((fill) => ({ ...fill, level: fill.price * (barsKnown ? splitPriceFactor(basisSplits ?? [], fill.date, basisDay) : 1) })),
    [fills, barsKnown, basisSplits, basisDay],
  );
  // A closed trade's prices are in the shares of its exit; an open lot's in those of the run's end.
  const tradeFactor = barsKnown && !isOpen ? splitPriceFactor(basisSplits ?? [], exitDate, basisDay) : 1;
  // With the bars as they traded, a price is drawn only where it is in the shares of its own day:
  // an entry price restated to a later day only when the bars show no adjustment between the two.
  const servedBars = candlesQuery.data?.candles ?? [];
  const lastDay = isOpen ? trade.current_price_session ?? entryDate : exitDate;
  const entryBasisDay = isOpen && !trade.restated_from ? entryDate : lastDay;
  const entryLevel = barsKnown || sameSharesOnBars(servedBars, entryDate, entryBasisDay) ? trade.entry_price * tradeFactor : null;
  const exitLevel =
    currentOrExitPrice != null && (barsKnown || sameSharesOnBars(servedBars, lastDay, lastDay)) ? currentOrExitPrice * tradeFactor : null;
  const candleSpanDays = axisSpanDays(candles[0]?.date, candles[candles.length - 1]?.date);
  let decisionAsOfIndex = candleIndexOnOrBefore(candles, entryDate);
  if (decisionAsOfIndex >= 0 && candles[decisionAsOfIndex]?.date === entryDate) decisionAsOfIndex -= 1;
  const decisionAsOfDate = decisionAsOfIndex >= 0
    ? candles[decisionAsOfIndex]!.date
    : addDays(entryDate, -1);
  const reviewEvents = decisionEvents.filter((event) =>
    event.ticker.toUpperCase() === trade.symbol.toUpperCase() &&
    event.as_of.slice(0, 10) >= decisionAsOfDate &&
    event.as_of.slice(0, 10) <= latestBound,
  );
  const meta = candlesQuery.data?.meta;
  // An open lot is valued at the last close the run recorded for its symbol, and the campaign at
  // that same price, from a closed trade too (#597, #1494, #1593); with no such close neither is
  // priced, and no price on the chart stands in for it.
  const lastCloseNote = isOpen ? openLastCloseNote(trade) : null;
  // In the campaign box, an opened lot with no close says why, as beneath its own Last close.
  const campaignLotReason = isOpen && trade.current_price == null ? lastCloseNote : null;
  const markNote = markLot?.current_price != null && markLot.current_price_on_last_session != null
    ? `${openLastCloseNote(markLot)}; still open`
    : "still open";
  const campaign = useMemo(
    () => campaignPerformance(fills, markPrice, partShares),
    [fills, markPrice, partShares],
  );
  // The gain by bar is the campaign's too: not drawn, with its shading, when the box isn't priced.
  // Nor when the bars can't be put in the campaign's shares (#1499), or the shares held at the end
  // of the run have no recorded close (#1593).
  const gainByBarUnknown = campaignNotPriced || !barsKnown || (heldAtEnd && markPrice == null);
  const markSeries = useMemo(
    () => (gainByBarUnknown ? [] : campaignMarkSeries(fills, runBars, partShares)),
    [fills, runBars, partShares, gainByBarUnknown],
  );
  const holdingRuns = useMemo(
    () => campaignHoldingSignRuns(markSeries),
    [markSeries],
  );
  // The readout names the campaign's gain on its flat bars too; the shading doesn't (#1547).
  const gainByDate = useMemo(
    () => new Map((gainByBarUnknown ? [] : campaignGainByBar(fills, runBars, partShares)).map((row) => [row.date, row])),
    [fills, runBars, partShares, gainByBarUnknown],
  );
  // The average line runs level across days between two entries with no shares held, up to the last mark.
  const averageLine = useMemo(() => {
    const lastDate = markSeries[markSeries.length - 1]?.date;
    return lastDate ? [...gainByDate.values()].filter((row) => row.date <= lastDate) : [];
  }, [gainByDate, markSeries]);

  // Chart layout calculations
  const chartMetrics = useMemo(() => {
    if (candles.length === 0) return null;

    let minPrice = Infinity;
    let maxPrice = -Infinity;
    let maxVolume = 0;

    for (const c of candles) {
      if (c.low < minPrice) minPrice = c.low;
      if (c.high > maxPrice) maxPrice = c.high;
      if (c.volume > maxVolume) maxVolume = c.volume;
    }

    // Include trade execution prices and campaign fills in vertical scale
    for (const level of [entryLevel, exitLevel]) {
      if (level == null) continue;
      minPrice = Math.min(minPrice, level);
      maxPrice = Math.max(maxPrice, level);
    }
    for (const fill of chartFills) {
      if (fill.level > 0) {
        minPrice = Math.min(minPrice, fill.level);
        maxPrice = Math.max(maxPrice, fill.level);
      }
    }

    const pricePadding = (maxPrice - minPrice) * 0.08 || 1.0;
    minPrice -= pricePadding;
    maxPrice += pricePadding;

    const width = 760;
    const priceHeight = 280;
    const volumeHeight = 60;
    const padding = { top: 20, right: 60, bottom: 25, left: 10 };

    const chartWidth = width - padding.left - padding.right;
    const slotWidth = chartWidth / candles.length;
    const candleWidth = Math.max(3, Math.min(14, slotWidth * 0.7));

    const scaleY = (p: number) =>
      padding.top +
      priceHeight -
      ((p - minPrice) / (maxPrice - minPrice)) * priceHeight;

    const scaleVol = (v: number) =>
      maxVolume > 0 ? (v / maxVolume) * volumeHeight : 0;

    const entryIdx = candles.findIndex((c) => c.date >= entryDate);
    let exitIdx = -1;
    for (let i = candles.length - 1; i >= 0; i--) {
      if (candles[i].date <= exitDate) {
        exitIdx = i;
        break;
      }
    }

    // Shares held at the end of the run are held to its last session, not to the last bar (#1593).
    const runEndIdx = runBars.length > 0 ? runBars.length - 1 : null;
    if (isOpen && runEndIdx != null) exitIdx = Math.min(exitIdx, runEndIdx);

    let campaignStartIdx: number | null = null;
    let campaignEndIdx: number | null = null;
    if (fills.length > 0) {
      const first = fills[0]!.date;
      const last = fills[fills.length - 1]!.date;
      const start = candles.findIndex((c) => c.date >= first);
      campaignStartIdx = start >= 0 ? start : null;
      let end = -1;
      for (let i = candles.length - 1; i >= 0; i--) {
        if (candles[i].date <= last) {
          end = i;
          break;
        }
      }
      const remaining = fills[fills.length - 1]!.openAfter;
      campaignEndIdx = remaining > 0 ? runEndIdx : end >= 0 ? end : null;
    }
    if (ordersCutShort) {
      // The span is the opened trade's own: an open lot is held to the end of the run.
      campaignStartIdx = null;
      campaignEndIdx = isOpen ? runEndIdx : null;
    }

    return {
      width,
      height: priceHeight + volumeHeight + padding.top + padding.bottom + 20,
      priceHeight,
      volumeHeight,
      padding,
      minPrice,
      maxPrice,
      maxVolume,
      slotWidth,
      candleWidth,
      scaleY,
      scaleVol,
      entryIdx: entryIdx >= 0 ? entryIdx : null,
      exitIdx: exitIdx >= 0 ? exitIdx : null,
      campaignStartIdx,
      campaignEndIdx,
    };
  }, [candles, runBars, entryLevel, exitLevel, entryDate, exitDate, fills, chartFills, ordersCutShort, isOpen]);

  const activeCandle =
    hoverIndex != null && candles[hoverIndex]
      ? candles[hoverIndex]
      : candles[candles.length - 1] ?? null;
  const activeRunBar = activeCandle ? runBars.find((bar) => bar.date === activeCandle.date) : undefined;
  const hoverMark = activeCandle ? gainByDate.get(activeCandle.date) : undefined;

  const isLong =
    trade.direction.toLowerCase() === "buy" ||
    trade.direction.toLowerCase() === "long";
  const isShort = !isLong;
  const isWin = trade.is_win;
  // A campaign with shares left and no last close has no total: its open part is unknown, not $0.
  // Nor has an open lot's campaign when any open lot of its symbol is unknown (#1494).
  const campaignUnpriced = campaignNotPriced || (campaign != null && campaign.remaining > 0 && campaign.markPrice == null);
  // Orders cut short before any fill still have a campaign box, which says why it is empty (#1569).
  const showCampaign = campaign != null || ordersCutShort;
  // Whether the campaign still holds shares: with its orders cut short, only an open lot tells.
  const campaignHolds = ordersCutShort ? isOpen : campaign != null && campaign.remaining > 0;
  // Why the opened lot has a close and no gain; a lot with no close says why beneath Last close.
  const gainReason = isOpen && trade.profit_loss == null && trade.current_price != null ? trade.profit_loss_reason ?? null : null;

  const [copiedLink, setCopiedLink] = useState(false);

  const hoverGainLoss = useMemo(() => {
    if (!activeRunBar || gainByBarUnknown) return null;
    if (hoverMark) {
      return {
        label: `Campaign ${hoverMark.totalPnl >= 0 ? "gain" : "loss"}:`,
        dollars: hoverMark.totalPnl,
        pct: hoverMark.returnPct,
        holding: hoverMark.remaining > 0 ? `${shares(hoverMark.remaining)} held` : "no shares held",
      };
    }
    const barDate = activeRunBar.date;
    const isPreEntry = barDate < entryDate;
    // An open lot has no exit: its `exitDate` only sets how far the chart runs.
    const isPostExit = !isOpen && barDate > exitDate;

    if (!isPreEntry && !isPostExit) {
      const diff = (activeRunBar.close - trade.entry_price) * (isLong ? 1 : -1);
      const dollars = diff * trade.quantity;
      const pct = trade.entry_price > 0 ? (diff / trade.entry_price) * 100 : 0;
      return {
        label: `Trade ${dollars >= 0 ? "gain" : "loss"}:`,
        dollars,
        pct,
        holding: `${shares(trade.quantity)} at ${atPrice(trade.entry_price)}`,
      };
    }
    if (isPostExit && trade.profit_loss != null && trade.return_pct != null) {
      return {
        label: `Trade ${trade.profit_loss >= 0 ? "gain" : "loss"}:`,
        dollars: trade.profit_loss,
        pct: trade.return_pct * 100,
        holding: "no shares held",
      };
    }
    return null;
  }, [activeRunBar, hoverMark, entryDate, exitDate, trade, isOpen, isLong, gainByBarUnknown]);
  // A bar inside the campaign whose gain isn't known reads as unknown, not as a bar before it.
  const hoverGainUnknown = activeRunBar != null && gainByBarUnknown && activeRunBar.date >= campaignStart;


  const handleShareLink = async () => {
    try {
      const url = new URL(window.location.href);
      url.searchParams.set("trade", trade.id);
      url.searchParams.set("campaign", trade.symbol);
      await navigator.clipboard.writeText(url.toString());
      setCopiedLink(true);
      setTimeout(() => setCopiedLink(false), 2000);
    } catch {
      // Fallback if clipboard API restricted
      const textarea = document.createElement("textarea");
      const url = new URL(window.location.href);
      url.searchParams.set("trade", trade.id);
      url.searchParams.set("campaign", trade.symbol);
      textarea.value = url.toString();
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand("copy");
      document.body.removeChild(textarea);
      setCopiedLink(true);
      setTimeout(() => setCopiedLink(false), 2000);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent size="full" className="max-h-[96dvh] w-[calc(100vw-1rem)] max-w-7xl overflow-hidden border-0 bg-transparent p-0 shadow-none animate-in fade-in duration-150">
      <div className="flex max-h-[96dvh] w-full max-w-7xl flex-col rounded-lg border border-line bg-surface shadow-2xl overflow-hidden">
        {/* Modal Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface-raised px-5 py-3.5 pr-12">
          <div className="min-w-0">
            <div className="flex items-center gap-2.5">
              <DialogTitle className="font-mono text-lg font-bold text-ink">
                {trade.symbol}
              </DialogTitle>
              <span
                className={`rounded px-2 py-0.5 font-mono text-[11px] font-bold uppercase ${
                  isLong
                    ? "bg-sky-500/20 text-sky-400 border border-sky-500/30"
                    : "bg-purple-500/20 text-purple-400 border border-purple-500/30"
                }`}
              >
                {isLong ? "LONG" : "SHORT"}
              </span>
              {isOpen ? (
                <span className="rounded border border-cyan-500/30 bg-cyan-500/20 px-2 py-0.5 font-mono text-[11px] font-bold text-cyan-300">
                  OPEN
                </span>
              ) : (
                <span
                  className={`rounded px-2 py-0.5 font-mono text-[11px] font-bold ${
                    trade.is_win
                      ? "bg-emerald-500/20 text-emerald-400"
                      : "bg-rose-500/20 text-rose-400"
                  }`}
                >
                  {trade.is_win ? "WIN" : "LOSS"}
                </span>
              )}
              {showCampaign ? (
                <span className="rounded border border-line bg-surface-sunk px-2 py-0.5 text-[11px] text-ink-muted">
                  Part of the {trade.symbol} campaign
                </span>
              ) : null}
            </div>
            {meta?.name ? (
              <p className="mt-0.5 truncate text-[11.5px] text-ink-muted">
                {meta.name} · {meta.category === "ETF" ? "ETF / Index Proxy" : (meta.sector || "Equity")} {meta.industry ? `(${meta.industry})` : ""}
              </p>
            ) : null}
          </div>

          <div className="flex items-center gap-4">
            <div className="text-right">
              <span className="text-[10px] uppercase font-semibold text-ink-faint">
                {isOpen ? "This trade, still open" : "This trade"}
              </span>
              <p data-testid="trade-profit-loss" className={`font-mono text-base font-bold ${gainColour(trade.profit_loss)}`}>
                {formatCurrency(trade.profit_loss)}
              </p>
              <span data-testid="trade-return" className={`font-mono text-[11px] font-semibold ${gainColour(trade.return_pct)}`}>
                {formatPct(trade.return_pct)}
              </span>
              {gainReason ? (
                <p data-testid="trade-gain-reason" className="mt-0.5 max-w-[16rem] text-[9.5px] text-ink-muted">{gainReason}</p>
              ) : null}
              {showCampaign ? (
                <p data-testid="campaign-total" className="mt-0.5 font-mono text-[9.5px] text-ink-muted">
                  {campaignUnpriced
                    ? `Whole campaign ${MISSING}`
                    : `Whole campaign ${formatCurrency(campaign?.totalPnl)} (${formatPct(campaign?.returnPct)})`}
                </p>
              ) : null}
            </div>

            <Button
              type="button"
              onClick={handleShareLink}
              title="Copy deep-link to this trade and campaign"
              variant="outline"
              size="sm"
              className="flex items-center gap-1.5 font-mono text-xs"
            >
              {copiedLink ? (
                <span className="text-emerald-400 font-bold">✓ Copied</span>
              ) : (
                <>
                  <span>🔗</span>
                  <span>Share</span>
                </>
              )}
            </Button>
          </div>
        </div>

        <DialogDescription className="sr-only">
          Price chart and trade details for {trade.symbol}.
        </DialogDescription>

        {/* The clicked trade first (#597); the whole campaign below it, labelled. */}
        <div data-testid="trade-details" className="grid grid-cols-2 gap-2 border-b border-line/60 bg-surface-sunk/50 px-5 py-2.5 sm:grid-cols-6 text-[11px]">

          <div>
            <span className="text-[10px] text-ink-faint">
              {isLong ? "Entry (buy)" : "Entry (short)"}
            </span>
            <p className="font-mono font-semibold text-ink">
              {atPrice(trade.entry_price)}
            </p>
            <span className="text-[9.5px] text-ink-muted">
              {formatDate(entryDate)}
            </span>
            {restatedNote ? (
              <p data-testid="restated-lot-note" className="mt-0.5 text-[9.5px] text-ink-muted">{restatedNote}</p>
            ) : null}
          </div>

          <div>
            <span className="text-[10px] text-ink-faint">
              {isOpen ? "Last close" : (isLong ? "Exit (sell)" : "Exit (cover)")}
            </span>
            <p className={`font-mono font-semibold ${currentOrExitPrice == null ? "text-ink-muted" : "text-ink"}`}>
              {atPrice(currentOrExitPrice)}
            </p>
            <span data-testid={isOpen ? "last-close-note" : undefined} className={isOpen ? "text-[9.5px] text-ink-muted" : "font-mono text-[9.5px] text-ink-muted"}>
              {isOpen ? lastCloseNote : formatDate(exitDate)}
            </span>
          </div>

          <div>
            <span className="text-[10px] text-ink-faint">Position size</span>
            <p className="font-mono font-semibold text-ink">
              {shares(trade.quantity)}
            </p>
            <span className="font-mono text-[9.5px] text-ink-muted">
              {formatMoney(trade.quantity * trade.entry_price)}
            </span>
          </div>

          <div>
            <span className="text-[10px] text-ink-faint">Time held</span>
            <p className="font-mono font-semibold text-ink">
              {heldFor(trade.duration) ?? (isOpen ? "Open" : MISSING)}
            </p>
            <span className="text-[9.5px] text-ink-muted">trade window</span>
          </div>

          <div>
            <span className="text-[10px] text-ink-faint" title={WORST_WHILE_OPEN}>Worst while open</span>
            <p className="font-mono font-semibold text-danger">
              {trade.mae != null ? formatCurrency(-Math.abs(trade.mae)) : MISSING}
            </p>
            <span className="font-mono text-[9.5px] text-danger/80">
              {/* A share of what the position cost: MAE is the whole position's dollars, not a share's. */}
              {trade.mae != null && cost > 0 ? formatPct(-Math.abs(trade.mae) / cost) : MISSING}
            </span>
          </div>

          <div>
            <span className="text-[10px] text-ink-faint" title={BEST_WHILE_OPEN}>Best while open</span>
            <p className="font-mono font-semibold text-accent">
              {trade.mfe != null ? formatCurrency(Math.max(0, trade.mfe)) : MISSING}
            </p>
            <span className="font-mono text-[9.5px] text-accent/80">
              {trade.mfe != null && cost > 0 ? formatPct(Math.max(0, trade.mfe) / cost) : MISSING}
            </span>
          </div>
        </div>
        {showCampaign ? (
          <section data-testid="campaign-details" aria-label={`Whole ${trade.symbol} campaign`} className="border-b border-line/60 px-5 py-2.5 text-[11px]">
            <h3 className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-ink-faint">
              Whole {trade.symbol} campaign: every fill, of which this trade is one part
            </h3>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-6">

              <div>
                <span className="text-[10px] text-ink-faint">Average buy price</span>
                <p data-testid="campaign-average-buy-price" className={`font-mono font-semibold ${campaignNotPriced ? "text-ink-muted" : "text-ink"}`}>
                  {campaignNotPriced ? MISSING : atPrice(campaign?.avgEntry)}
                </p>
                <span className="text-[9.5px] text-ink-muted">every buy, sold shares included</span>
              </div>
              <div>
                <span className="text-[10px] text-ink-faint">
                  {campaignHolds ? "Last close" : "Last sell"}
                </span>
                <p className="font-mono font-semibold text-ink">
                  {atPrice(campaignHolds ? (campaign ? campaign.markPrice : markPrice) : ordersCutShort ? null : campaign?.lastSellPrice)}
                </p>
                {/* The opened lot's own close and note, or its own reason for having none. */}
                <span data-testid="campaign-last-close-note" className={campaignLotReason ? "text-[9.5px] text-ink-muted" : "font-mono text-[9.5px] text-ink-muted"}>
                  {campaignHolds ? campaignLotReason ?? markNote : formatDate(ordersCutShort ? null : campaign?.lastFillDate)}
                </span>
              </div>
              <div>
                <span className="text-[10px] text-ink-faint">Shares</span>
                <p className="font-mono font-semibold text-ink">
                  {basisUnknown ? MISSING : shareCount(shareTotals.bought)} in / {basisUnknown ? MISSING : shareCount(shareTotals.sold)} out
                </p>
                <span className="font-mono text-[9.5px] text-ink-muted">
                  {campaignNotPriced ? MISSING : shareCount(shareTotals.remaining)} left · {atPrice(ordersCutShort ? null : campaign?.cashIn)} paid
                </span>
              </div>
              <div>
                <span className="text-[10px] text-ink-faint">Campaign window</span>
                <p className="font-mono font-semibold text-ink">
                  {formatDate(campaign?.firstDate)} → {campaignHolds ? "open" : formatDate(ordersCutShort ? null : campaign?.lastFillDate)}
                </p>
                <span className="text-[9.5px] text-ink-muted">every fill of the ticker</span>
              </div>
              <div>
                <span className="text-[10px] text-ink-faint">Sold for</span>
                <p data-testid="campaign-sold-for" className={`font-mono font-semibold ${campaignNotPriced ? "text-ink-muted" : "text-ink"}`}>
                  {campaignNotPriced ? MISSING : atPrice(campaign?.cashOut)}
                </p>
                <span className="font-mono text-[9.5px] text-ink-muted">all sells so far</span>
              </div>
              <div>
                <span className="text-[10px] text-ink-faint">Held, at the last close</span>
                <p data-testid="campaign-held" className={`font-mono font-semibold ${campaignUnpriced ? "text-ink-muted" : "text-ink"}`}>
                  {campaignUnpriced ? MISSING : atPrice(campaign?.held)}
                </p>
                <span className="font-mono text-[9.5px] text-ink-muted">
                  {campaignUnpriced ? "not priced" : campaignHolds ? "not a stop — test ended" : "no shares held"}
                </span>
              </div>
            </div>
            {ordersCutShort ? (
              <p data-testid="campaign-orders-cut-short" className="mt-1.5 text-[10.5px] text-ink-muted">
                {campaignOrdersCutShortWords(trade.symbol)}
              </p>
            ) : lotsNotLoaded ? (
              <p data-testid="campaign-lots-not-loaded" className="mt-1.5 flex items-center gap-2 text-[10.5px] text-ink-muted">
                <span>{LOTS_NOT_LOADED_BOX}</span>
                <TryAgainButton retrying={openLotsQuery.isFetching} onClick={() => void openLotsQuery.refetch()} />
              </p>
            ) : unknownOpenLot ? (
              <p data-testid="campaign-not-priced" className="mt-1.5 text-[10.5px] text-ink-muted">
                {campaignNotPricedWords(trade.symbol)}
              </p>
            ) : basisUnknown ? (
              basisReason ? (
                <p data-testid="campaign-basis-unknown" className="mt-1.5 text-[10.5px] text-ink-muted">{basisReason}</p>
              ) : null
            ) : campaignNotPriced ? null : (
              partShares.map((part) => (
                <p key={part.date} data-testid="campaign-part-share" className="mt-1.5 text-[10.5px] text-ink-muted">
                  {partSharePaidWords(part)}
                </p>
              ))
            )}
          </section>
        ) : null}

        {/* Educational Callout for Short Trades */}
        {isShort && trade.return_pct != null ? (
          <div className="mx-5 mt-2.5 rounded border border-purple-500/30 bg-purple-500/10 px-3 py-1.5 text-[11px] text-purple-300">
            <span className="font-semibold">ℹ️ Short Position Mechanics:</span> Opened SHORT at {atPrice(trade.entry_price)} and COVERED at {atPrice(currentOrExitPrice)}. Price {trade.return_pct >= 0 ? "fell" : "rose"} by {formatPercent(Math.abs(trade.return_pct))} during the holding window, resulting in a {trade.is_win ? "profit" : "loss"}.
          </div>
        ) : null}

        {/* Notice for Mock / Synthetic Price Divergence */}
        {candles.length > 0 && entryLevel != null && (entryLevel < Math.min(...candles.map(c => c.low)) * 0.85 || entryLevel > Math.max(...candles.map(c => c.high)) * 1.15) ? (
          <div className="mx-5 mt-2 rounded border border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-[11px] text-amber-300">
            <span className="font-semibold">⚠️ Synthetic Test Record:</span> This trade record is from an earlier simulated/mock sweep with test prices ({atPrice(entryLevel)} → {atPrice(exitLevel)}) that differ from the market's daily prices ({atPrice(Math.min(...candles.map(c => c.low)))}–{atPrice(Math.max(...candles.map(c => c.high)))}). Real backtests fill at those daily prices.
          </div>
        ) : null}

        {/* Candlestick Interactive Body */}
        {/* Below 1280 px the chart and the review are one column that scrolls with the window: a side
            column there is too short to read (#1559). From 1280 px they are two columns, each scrolling. */}
        <div data-testid="trade-window-body" className="min-h-0 flex-1 overflow-y-auto xl:grid xl:grid-cols-[minmax(0,1fr)_minmax(22rem,36%)] xl:overflow-hidden">
        <div data-testid="trade-window-chart" className="p-5 xl:min-h-0 xl:overflow-y-auto">
          {candlesQuery.isLoading ? (
            <div className="flex h-72 items-center justify-center text-[12px] text-ink-muted">
              Loading daily prices…
            </div>
          ) : candlesQuery.isError ? (
            <div className="flex h-72 items-center justify-center text-[12px] text-danger">
              {(candlesQuery.error as Error).message}
            </div>
          ) : !chartMetrics || candles.length === 0 ? (
            <div className="flex h-72 items-center justify-center text-[12px] text-ink-muted">
              No historical price candles found for ticker {trade.symbol} in this time window.
            </div>
          ) : (
            <div className="space-y-2">
              {/* Active Candle Hover Info Bar */}
              {activeCandle ? (
                <div className="flex flex-wrap items-center gap-4 font-mono text-[11px] text-ink-muted bg-surface-sunk/80 rounded px-3 py-1.5 border border-line/60">
                  <span className="text-ink font-semibold">{formatDate(activeCandle.date)}</span>
                  <span>O: <span className="text-ink">{atPrice(activeCandle.open)}</span></span>
                  <span>H: <span className="text-ink">{atPrice(activeCandle.high)}</span></span>
                  <span>L: <span className="text-ink">{atPrice(activeCandle.low)}</span></span>
                  <span>C: <span className="text-ink">{atPrice(activeCandle.close)}</span></span>
                  <span>Vol: <span className="text-ink">{formatNumber(activeCandle.volume)}</span></span>
                  <span
                    className={
                      activeCandle.close >= activeCandle.open
                        ? "text-emerald-400 font-semibold"
                        : "text-rose-400 font-semibold"
                    }
                  >
                    {formatPct((activeCandle.close - activeCandle.open) / activeCandle.open)}
                  </span>
                  {hoverGainLoss != null ? (
                    <span
                      className={`inline-flex items-center gap-1.5 rounded px-2.5 py-0.5 font-bold ${
                        hoverGainLoss.dollars >= 0
                          ? "bg-emerald-500/20 text-emerald-400 border border-emerald-500/30"
                          : "bg-rose-500/20 text-rose-400 border border-rose-500/30"
                      }`}
                    >
                      <span>{hoverGainLoss.label}</span>
                      <span>
                        {formatCurrency(hoverGainLoss.dollars)}
                      </span>
                      <span>
                        ({formatPct(hoverGainLoss.pct / 100)})
                      </span>
                      <span className="text-[10px] font-normal opacity-85">· {hoverGainLoss.holding}</span>
                    </span>
                  ) : hoverGainUnknown ? (
                    <span data-testid="hover-gain-unknown" className="text-ink-muted">{MISSING}</span>
                  ) : activeCandle.date < campaignStart ? (
                    <span className="text-ink-faint italic text-[10px]">
                      Pre-entry base setup candle
                    </span>
                  ) : null}
                  {fills
                    .filter((f) => f.date === activeCandle.date)
                    .map((f) => (
                      <span
                        key={`${f.kind}-${f.qty}-${f.price}`}
                        className="font-semibold"
                        style={{ color: CAMPAIGN_FILL_COLORS[f.kind] }}
                      >
                        {f.label} {atPrice(f.price)}
                      </span>
                    ))}
                </div>
              ) : null}

              {/* SVG Candlestick Canvas */}
              <div className="relative overflow-x-auto rounded border border-line bg-surface-raised p-2">
                <svg
                  viewBox={`0 0 ${chartMetrics.width} ${chartMetrics.height}`}
                  className="w-full h-auto select-none"
                  onMouseLeave={() => setHoverIndex(null)}
                >
                  <defs>
                    <linearGradient id="holdingSpanPos" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#10b981" stopOpacity="0.18" />
                      <stop offset="100%" stopColor="#10b981" stopOpacity="0.04" />
                    </linearGradient>
                    <linearGradient id="holdingSpanNeg" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#f43f5e" stopOpacity="0.18" />
                      <stop offset="100%" stopColor="#f43f5e" stopOpacity="0.04" />
                    </linearGradient>
                  </defs>

                  {/* Horizontal Grid lines & Price Labels */}
                  {[0, 0.25, 0.5, 0.75, 1.0].map((ratio) => {
                    const price =
                      chartMetrics.minPrice +
                      (1 - ratio) *
                        (chartMetrics.maxPrice - chartMetrics.minPrice);
                    const y =
                      chartMetrics.padding.top + ratio * chartMetrics.priceHeight;
                    return (
                      <g key={ratio}>
                        <line
                          x1={chartMetrics.padding.left}
                          y1={y}
                          x2={chartMetrics.width - chartMetrics.padding.right}
                          y2={y}
                          stroke="currentColor"
                          className="text-line/40"
                          strokeDasharray="3 3"
                        />
                        <text
                          x={chartMetrics.width - chartMetrics.padding.right + 6}
                          y={y + 3.5}
                          className="font-mono text-[9px] fill-ink-faint"
                        >
                          {atPrice(price)}
                        </text>
                      </g>
                    );
                  })}

                  {/* Holding Period Span Overlay — campaign MTM by bar, else FIFO lot */}
                  {holdingRuns.length > 0
                    ? holdingRuns.map((run) => {
                        const startIdx = candleIndexOnOrAfter(candles, run.startDate);
                        const endIdx = candleIndexOnOrBefore(candles, run.endDate);
                        if (startIdx < 0 || endIdx < 0) return null;
                        const x1 =
                          chartMetrics.padding.left + startIdx * chartMetrics.slotWidth;
                        const x2 =
                          chartMetrics.padding.left +
                          (endIdx + 1) * chartMetrics.slotWidth;
                        return (
                          <rect
                            key={`${run.startDate}-${run.endDate}-${run.positive ? "pos" : "neg"}`}
                            x={x1}
                            y={chartMetrics.padding.top}
                            width={Math.max(12, x2 - x1)}
                            height={chartMetrics.priceHeight}
                            fill={run.positive ? "url(#holdingSpanPos)" : "url(#holdingSpanNeg)"}
                            stroke={run.positive ? "#10b981" : "#f43f5e"}
                            strokeOpacity="0.35"
                            strokeDasharray="2 2"
                          />
                        );
                      })
                    : (() => {
                        const startIdx =
                          chartMetrics.campaignStartIdx ?? chartMetrics.entryIdx;
                        const endIdx =
                          chartMetrics.campaignEndIdx ?? chartMetrics.exitIdx;
                        if (startIdx == null || endIdx == null) return null;
                        const x1 =
                          chartMetrics.padding.left + startIdx * chartMetrics.slotWidth;
                        const x2 =
                          chartMetrics.padding.left +
                          (endIdx + 1) * chartMetrics.slotWidth;
                        const lotWin = trade.is_win;
                        return (
                          <rect
                            x={x1}
                            y={chartMetrics.padding.top}
                            width={Math.max(12, x2 - x1)}
                            height={chartMetrics.priceHeight}
                            fill={lotWin == null ? "none" : lotWin ? "url(#holdingSpanPos)" : "url(#holdingSpanNeg)"}
                            stroke={lotWin == null ? "#64748b" : lotWin ? "#10b981" : "#f43f5e"}
                            strokeOpacity="0.35"
                            strokeDasharray="2 2"
                          />
                        );
                      })()}

                  {/* FIFO lot levels — hidden when campaign MTM is on the chart */}
                  {markSeries.length === 0 ? (
                    <>
                      {entryLevel != null ? (
                        <line
                          data-testid="entry-level"
                          x1={chartMetrics.padding.left}
                          y1={chartMetrics.scaleY(entryLevel)}
                          x2={chartMetrics.width - chartMetrics.padding.right}
                          y2={chartMetrics.scaleY(entryLevel)}
                          stroke={isLong ? "#10b981" : "#a855f7"}
                          strokeWidth="1.5"
                          strokeDasharray="4 3"
                        />
                      ) : null}
                      {exitLevel != null ? (
                        <line
                          data-testid="exit-level"
                          x1={chartMetrics.padding.left}
                          y1={chartMetrics.scaleY(exitLevel)}
                          x2={chartMetrics.width - chartMetrics.padding.right}
                          y2={chartMetrics.scaleY(exitLevel)}
                          stroke={isOpen ? "#06b6d4" : trade.is_win ? "#10b981" : "#f43f5e"}
                          strokeWidth="1.5"
                          strokeDasharray="4 3"
                        />
                      ) : null}
                    </>
                  ) : null}

                  {/* Volume Separator Line */}
                  <line
                    x1={chartMetrics.padding.left}
                    y1={chartMetrics.padding.top + chartMetrics.priceHeight + 15}
                    x2={chartMetrics.width - chartMetrics.padding.right}
                    y2={chartMetrics.padding.top + chartMetrics.priceHeight + 15}
                    stroke="currentColor"
                    className="text-line"
                  />

                  {/* Candlesticks and Volume Bars */}
                  {candles.map((c, i) => {
                    const isBull = c.close >= c.open;
                    const color = isBull ? "#10b981" : "#f43f5e";
                    const xCenter =
                      chartMetrics.padding.left +
                      i * chartMetrics.slotWidth +
                      chartMetrics.slotWidth / 2;
                    const xBox = xCenter - chartMetrics.candleWidth / 2;

                    const yHigh = chartMetrics.scaleY(c.high);
                    const yLow = chartMetrics.scaleY(c.low);
                    const yOpen = chartMetrics.scaleY(c.open);
                    const yClose = chartMetrics.scaleY(c.close);

                    const boxTop = Math.min(yOpen, yClose);
                    const boxHeight = Math.max(2, Math.abs(yClose - yOpen));

                    // Volume bar
                    const volBarHeight = chartMetrics.scaleVol(c.volume);
                    const volY =
                      chartMetrics.padding.top +
                      chartMetrics.priceHeight +
                      15 +
                      chartMetrics.volumeHeight -
                      volBarHeight;

                    const isHovered = hoverIndex === i;

                    return (
                      <g
                        key={c.date}
                        className="cursor-pointer"
                        onMouseEnter={() => setHoverIndex(i)}
                      >
                        {/* Hover vertical crosshair */}
                        {isHovered ? (
                          <line
                            x1={xCenter}
                            y1={chartMetrics.padding.top}
                            x2={xCenter}
                            y2={
                              chartMetrics.padding.top +
                              chartMetrics.priceHeight +
                              15 +
                              chartMetrics.volumeHeight
                            }
                            stroke="currentColor"
                            className="text-accent-ink/60"
                            strokeDasharray="2 2"
                          />
                        ) : null}

                        {/* High/Low Wick line */}
                        <line
                          x1={xCenter}
                          y1={yHigh}
                          x2={xCenter}
                          y2={yLow}
                          stroke={color}
                          strokeWidth="1.2"
                        />

                        {/* Candle Body Rect */}
                        <rect
                          x={xBox}
                          y={boxTop}
                          width={chartMetrics.candleWidth}
                          height={boxHeight}
                          fill={isBull ? "#10b981" : "#f43f5e"}
                          stroke={color}
                          strokeWidth="0.5"
                          rx="0.5"
                        />

                        {/* Volume Bar */}
                        <rect
                          x={xBox}
                          y={volY}
                          width={chartMetrics.candleWidth}
                          height={Math.max(1, volBarHeight)}
                          fill={color}
                          opacity={isHovered ? "0.8" : "0.35"}
                        />

                        {/* Date label tick every few bars */}
                        {i % Math.max(1, Math.floor(candles.length / 7)) === 0 ? (
                          <text
                            x={xCenter}
                            y={
                              chartMetrics.padding.top +
                              chartMetrics.priceHeight +
                              chartMetrics.volumeHeight +
                              32
                            }
                            textAnchor="middle"
                            className="font-mono text-[8.5px] fill-ink-faint"
                          >
                            {formatAxisDate(c.date, candleSpanDays)}
                          </text>
                        ) : null}
                      </g>
                    );
                  })}
                  {averageLine.length > 0 ? (
                    <polyline
                      points={averageLine
                        .map((m) => {
                          const i = candleIndexOnOrAfter(candles, m.date);
                          if (i < 0) return null;
                          const x =
                            chartMetrics.padding.left +
                            i * chartMetrics.slotWidth +
                            chartMetrics.slotWidth / 2;
                          return `${x},${chartMetrics.scaleY(m.avgEntry)}`;
                        })
                        .filter(Boolean)
                        .join(" ")}
                      fill="none"
                      stroke="#38bdf8"
                      strokeWidth="1.4"
                      strokeDasharray="4 3"
                    />
                  ) : exitLevel == null ? null : (
                    <line
                      x1={chartMetrics.padding.left}
                      y1={chartMetrics.scaleY(exitLevel)}
                      x2={chartMetrics.width - chartMetrics.padding.right}
                      y2={chartMetrics.scaleY(exitLevel)}
                      stroke={isOpen ? "#06b6d4" : trade.is_win ? "#10b981" : "#f43f5e"}
                      strokeWidth="1.5"
                      strokeDasharray="4 3"
                    />
                  )}

                  {/* Volume Separator Line */}
                  <line
                    x1={chartMetrics.padding.left}
                    y1={chartMetrics.padding.top + chartMetrics.priceHeight + 15}
                    x2={chartMetrics.width - chartMetrics.padding.right}
                    y2={chartMetrics.padding.top + chartMetrics.priceHeight + 15}
                    stroke="#334155"
                    strokeWidth="1"
                    strokeDasharray="2 2"
                  />

                  {/* Entry Execution Badge Overlay (lot-only when no campaign fills) */}
                  {fills.length < 2 && entryLevel != null && chartMetrics.entryIdx != null && chartMetrics.entryIdx >= 0 ? (
                    (() => {
                      const x =
                        chartMetrics.padding.left +
                        chartMetrics.entryIdx * chartMetrics.slotWidth +
                        chartMetrics.slotWidth / 2;
                      const y = chartMetrics.scaleY(entryLevel);
                      const entryLabel = isLong
                        ? `Buy ${formatMoney(trade.entry_price, { digits: 2 })}`
                        : `Short ${formatMoney(trade.entry_price, { digits: 2 })}`;
                      const bgFill = isLong ? "#0369a1" : "#7e22ce";
                      const borderCol = isLong ? "#38bdf8" : "#c084fc";

                      return (
                        <g transform={`translate(${x}, ${y})`}>
                          <circle r="4" fill={borderCol} />
                          <polygon
                            points={isLong ? "-4,-7 4,-7 0,-1" : "-4,7 4,7 0,1"}
                            fill={borderCol}
                          />
                          <rect
                            x="-28"
                            y={isLong ? "-22" : "9"}
                            width="56"
                            height="14"
                            rx="3"
                            fill={bgFill}
                            stroke={borderCol}
                            strokeWidth="1"
                          />
                          <text
                            x="0"
                            y={isLong ? "-12" : "19"}
                            textAnchor="middle"
                            fill="#ffffff"
                            fontSize="8.5"
                            fontWeight="bold"
                            fontFamily="monospace"
                          >
                            {entryLabel}
                          </text>
                        </g>
                      );
                    })()
                  ) : null}

                  {/* Exit Execution Badge Overlay (lot-only when no campaign fills) */}
                  {fills.length < 2 && currentOrExitPrice != null && exitLevel != null && chartMetrics.exitIdx != null && chartMetrics.exitIdx >= 0 ? (
                    (() => {
                      const x =
                        chartMetrics.padding.left +
                        chartMetrics.exitIdx * chartMetrics.slotWidth +
                        chartMetrics.slotWidth / 2;
                      const y = chartMetrics.scaleY(exitLevel);
                      const exitLabel = isOpen
                        ? `Last close ${formatMoney(currentOrExitPrice, { digits: 2 })}`
                        : isLong
                        ? `Sell ${formatMoney(currentOrExitPrice, { digits: 2 })}`
                        : `Cover ${formatMoney(currentOrExitPrice, { digits: 2 })}`;
                      const bgFill = isOpen ? "#0e7490" : (isWin ? "#065f46" : "#881337");
                      const borderCol = isOpen ? "#22d3ee" : (isWin ? "#10b981" : "#f43f5e");

                      return (
                        <g transform={`translate(${x}, ${y})`}>
                          <circle r="4" fill={borderCol} />
                          <polygon
                            points={isLong ? "-4,7 4,7 0,1" : "-4,-7 4,-7 0,-1"}
                            fill={borderCol}
                          />
                          <rect
                            x={isOpen ? "-42" : "-30"}
                            y={isLong ? "9" : "-22"}
                            width={isOpen ? "84" : "60"}
                            height="14"
                            rx="3"
                            fill={bgFill}
                            stroke={borderCol}
                            strokeWidth="1"
                          />
                          <text
                            x="0"
                            y={isLong ? "19" : "-12"}
                            textAnchor="middle"
                            className="font-mono text-[8.5px] font-bold fill-slate-100"
                          >
                            {exitLabel}
                          </text>
                        </g>
                      );
                    })()
                  ) : null}

                  {chartFills.map((fill, i) => {
                    let idx = candles.findIndex((c) => c.date === fill.date);
                    if (idx < 0) {
                      idx = candles.findIndex((c) => c.date >= fill.date);
                    }
                    if (idx < 0) return null;
                    const stack = chartFills
                      .filter((f) => f.date === fill.date)
                      .findIndex((f) => f === fill);
                    const x =
                      chartMetrics.padding.left +
                      idx * chartMetrics.slotWidth +
                      chartMetrics.slotWidth / 2;
                    const y = chartMetrics.scaleY(fill.level);
                    const color = CAMPAIGN_FILL_COLORS[fill.kind];
                    const isBuy = fill.side === "buy";
                    const labelY = (isBuy ? -16 : 22) + (isBuy ? -1 : 1) * stack * 14;
                    const labelW = Math.max(52, fill.label.length * 6.2);
                    return (
                      <g
                        key={`${fill.date}-${fill.kind}-${i}`}
                        transform={`translate(${x}, ${y})`}
                      >
                        <polygon
                          points={isBuy ? "-5,6 5,6 0,-5" : "-5,-6 5,-6 0,5"}
                          fill={color}
                          stroke="#0f172a"
                          strokeWidth="0.6"
                        />
                        <rect
                          x={-labelW / 2}
                          y={labelY - 10}
                          width={labelW}
                          height="13"
                          rx="3"
                          fill="#0f172a"
                          stroke={color}
                          strokeWidth="1"
                          opacity="0.92"
                        />
                        <text
                          x="0"
                          y={labelY}
                          textAnchor="middle"
                          fill={color}
                          fontSize="8"
                          fontWeight="bold"
                          fontFamily="monospace"
                        >
                          {fill.label}
                        </text>
                      </g>
                    );
                  })}

                  {/* Interactive Floating Hover Gain/Loss Crosshair Badge */}
                  {hoverIndex != null && candles[hoverIndex] && hoverGainLoss != null && chartMetrics ? (() => {
                    const c = candles[hoverIndex]!;
                    const xCenter = chartMetrics.padding.left + hoverIndex * chartMetrics.slotWidth + chartMetrics.slotWidth / 2;
                    const gainText = `${hoverGainLoss.label} ${formatCurrency(hoverGainLoss.dollars)} (${formatPct(hoverGainLoss.pct / 100)})`;
                    // As wide as its longer line: a monospace character at size 10 is just over 6 wide.
                    const tooltipW = Math.max(190, Math.ceil(gainText.length * 6.1) + 16);
                    const tooltipH = 34;
                    const clampX = Math.max(
                      chartMetrics.padding.left + tooltipW / 2 + 6,
                      Math.min(chartMetrics.width - chartMetrics.padding.right - tooltipW / 2 - 6, xCenter)
                    );
                    const tooltipY = chartMetrics.padding.top + 6;
                    const isPositive = hoverGainLoss.dollars >= 0;
                    const badgeColor = isPositive ? "#10b981" : "#f43f5e";

                    return (
                      <g pointerEvents="none" transform={`translate(${clampX}, ${tooltipY})`}>
                        <rect
                          x={-tooltipW / 2}
                          y={0}
                          width={tooltipW}
                          height={tooltipH}
                          rx={5}
                          fill="#090d16"
                          stroke={badgeColor}
                          strokeWidth="1.2"
                          opacity="0.96"
                        />
                        <text
                          x={-tooltipW / 2 + 8}
                          y={13}
                          fill="#94a3b8"
                          fontSize="9"
                          fontFamily="monospace"
                          fontWeight="bold"
                        >
                          {formatDate(c.date)} · close {atPrice(c.close)}
                        </text>
                        <text
                          x={-tooltipW / 2 + 8}
                          y={26}
                          fill={badgeColor}
                          fontSize="10"
                          fontFamily="monospace"
                          fontWeight="bold"
                        >
                          {gainText}
                        </text>
                      </g>
                    );
                  })() : null}
                </svg>
              </div>
              {/* One bar's average is a point, which draws no line. */}
              {averageLine.length > 1 ? (
                <p className="px-1 text-[10.5px] text-ink-muted">{AVERAGE_LINE_NOTE}</p>
              ) : null}
              {fills.length > 0 ? (
                <div className="overflow-x-auto rounded border border-line">
                  <WorkspaceTable data-testid="campaign-fills" className="w-full text-left text-[11px] font-mono">
                    <WorkspaceTableHeader className="bg-surface-sunk text-[10px] uppercase tracking-wider text-ink-faint">
                      <WorkspaceTableRow>
                        <WorkspaceTableHead className="px-2 py-1.5">Date</WorkspaceTableHead>
                        <WorkspaceTableHead className="px-2 py-1.5">Side</WorkspaceTableHead>
                        <WorkspaceTableHead className="px-2 py-1.5">Role</WorkspaceTableHead>
                        <WorkspaceTableHead className="px-2 py-1.5 text-right">Qty</WorkspaceTableHead>
                        <WorkspaceTableHead className="px-2 py-1.5 text-right">Fill</WorkspaceTableHead>
                        <WorkspaceTableHead className="px-2 py-1.5 text-right">Open after</WorkspaceTableHead>
                      </WorkspaceTableRow>
                    </WorkspaceTableHeader>
                    <WorkspaceTableBody>
                      {fillRows.map(({ split, fill: f }, i) => f == null ? (
                        <WorkspaceTableRow
                          key={`${split.date}-split`}
                          data-testid="campaign-split-row"
                          className="border-t border-line/70"
                          title={split.partShare ? partSharePaidWords(split.partShare) : undefined}
                        >
                          <WorkspaceTableCell className="whitespace-nowrap px-2 py-1 text-ink">{formatDate(split.date)}</WorkspaceTableCell>
                          <WorkspaceTableCell className="px-2 py-1" />
                          <WorkspaceTableCell className="px-2 py-1 text-ink-muted">Split</WorkspaceTableCell>
                          <WorkspaceTableCell className="px-2 py-1" />
                          <WorkspaceTableCell className="px-2 py-1" />
                          <WorkspaceTableCell className="px-2 py-1 text-right tabular-nums text-ink">
                            {split.quantityAfter == null ? MISSING : shares(split.quantityAfter)}
                          </WorkspaceTableCell>
                        </WorkspaceTableRow>
                      ) : (
                        <WorkspaceTableRow key={`${f.date}-${f.kind}-${i}`} className="border-t border-line/70">
                          <WorkspaceTableCell className="whitespace-nowrap px-2 py-1 text-ink">{formatDate(f.date)}</WorkspaceTableCell>
                          <WorkspaceTableCell
                            className={`px-2 py-1 font-semibold ${
                              f.side === "buy" ? "text-emerald-400" : "text-rose-400"
                            }`}
                          >
                            {f.side.toUpperCase()}
                          </WorkspaceTableCell>
                          <WorkspaceTableCell className="px-2 py-1" style={{ color: CAMPAIGN_FILL_COLORS[f.kind] }}>
                            {f.label}
                          </WorkspaceTableCell>
                          <WorkspaceTableCell className="px-2 py-1 text-right tabular-nums text-ink">
                            {formatNumber(f.side === "buy" ? Math.abs(f.qty) : -Math.abs(f.qty), { sign: "always" })}
                          </WorkspaceTableCell>
                          <WorkspaceTableCell className="px-2 py-1 text-right tabular-nums text-ink">
                            {atPrice(f.price)}
                          </WorkspaceTableCell>
                          <WorkspaceTableCell className="px-2 py-1 text-right tabular-nums text-ink">
                            {campaignNotPriced ? MISSING : shares(f.openAfter)}
                          </WorkspaceTableCell>
                        </WorkspaceTableRow>
                      ))}
                    </WorkspaceTableBody>
                    <WorkspaceTableFooter className="border-t border-line bg-surface-sunk/60 text-ink">
                      <WorkspaceTableRow>
                        <WorkspaceTableCell className="px-2 py-1.5" colSpan={3}>
                          Bought {basisUnknown ? MISSING : shareCount(shareTotals.bought)} · sold {basisUnknown ? MISSING : shareCount(shareTotals.sold)}
                          {campaignNotPriced
                            ? null
                            : shareTotals.remaining > 0
                              ? ` · ${shares(shareTotals.remaining)} still open, not yet sold`
                              : " · flat"}
                        </WorkspaceTableCell>
                        <WorkspaceTableCell className="px-2 py-1.5 text-right tabular-nums" colSpan={3}>
                          Net {campaignNotPriced ? MISSING : shares(shareTotals.remaining)}
                        </WorkspaceTableCell>
                      </WorkspaceTableRow>
                    </WorkspaceTableFooter>
                  </WorkspaceTable>
                  {symbolCampaign.splits.length > 0 ? (
                    <p data-testid="campaign-fills-split-note" className="border-t border-line/70 px-2 py-1.5 font-sans text-[10.5px] text-ink-muted">
                      {fillsSplitNote(paidOutShares)}
                    </p>
                  ) : null}
                </div>
              ) : ordersQuery.isFetching ? (
                <p className="px-1 font-mono text-[10px] text-ink-faint">
                  Loading campaign fills…
                </p>
              ) : null}
            </div>
          )}
        </div>
        <aside className="border-t border-line xl:min-h-0 xl:overflow-hidden xl:border-l xl:border-t-0" aria-label={`${trade.symbol} historical strategy review`}>
          <StockIntrospectionPanel
            ticker={trade.symbol}
            asOfDate={decisionAsOfDate}
            compact
            fit
            decisionEvents={v3 ? undefined : reviewEvents}
            decisions={v3 && runId ? (
              <TradeDecisions
                runId={runId}
                ticker={trade.symbol}
                openedOn={entryDate}
                entry={tradeEntry}
                onRetryOrders={retryTradeEntry}
                retryingOrders={ordersQuery.isFetching || openLotsQuery.isFetching}
                firstFill={ordersQuery.isPending ? null : campaignStart}
                end={isOpen ? null : campaignEnd}
                strategyHash={strategyHash}
              />
            ) : undefined}
            decisionStart={decisionAsOfDate}
            decisionEnd={latestBound}
            strategyHash={strategyHash}
            sourceLabel="Recorded backtest decisions"
            contextLabel={`Historical stock context · through ${formatDate(decisionAsOfDate)} (before entry session)`}
          />
        </aside>
        </div>

        {/* Modal Footer */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line bg-surface-raised px-5 py-2.5 text-[11px] text-ink-muted font-mono">
          <details data-testid="trade-technical-details" className="min-w-0">
            <summary className="cursor-pointer select-none">Technical details</summary>
            <div className="mt-1.5 flex flex-wrap items-center gap-3">
            <span>
              Price source:{" "}
              <code className="text-ink font-semibold">
                {candlesQuery.data?.source || "daily_prices"}
              </code>
              {candles.length > 0 ? ` · ${candles.length} bars` : ""}
            </span>
            {candlesQuery.data?.source ? (
              <CopyIdBadge
                id={`${trade.symbol} (${startWindow}..${endWindow})`}
                label="Bars"
                truncate={false}
              />
            ) : null}
            {runId ? (
              <>
                <CopyIdBadge
                  id={`/api/backtests/runs/${runId}/closed-trades?campaign=${trade.symbol}`}
                  label="Campaign Trades API"
                  truncate={false}
                />
                <CopyIdBadge
                  id={`/api/backtests/runs/${runId}/orders?campaign=${trade.symbol}`}
                  label="Campaign Orders API"
                  truncate={false}
                />
              </>
            ) : null}
              <IdBadge kind="trade" id={trade.id} />
            </div>
          </details>
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            Close Chart (Esc)
          </Button>
        </div>
      </div>
      </DialogContent>
    </Dialog>
  );
}
