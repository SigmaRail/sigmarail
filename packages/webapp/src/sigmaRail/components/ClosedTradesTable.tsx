import { useMemo, useState } from "react";
import { Badge } from "@sb/webapp-core/components/ui/badge";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Input } from "@sb/webapp-core/components/ui/input";
import { Tabs, TabsList, TabsTrigger } from "@sb/webapp-core/components/ui/tabs";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@sb/webapp-core/components/ui/select";
import {
  Table as WorkspaceTable,
  TableBody as WorkspaceTableBody,
  TableCell as WorkspaceTableCell,
  TableHead as WorkspaceTableHead,
  TableHeader as WorkspaceTableHeader,
  TableRow as WorkspaceTableRow,
} from "@sb/webapp-core/components/ui/table";
import type { ClosedTradeItem } from "../types";
import type { ChartOrigin } from "../routes";
import { TickerLink } from "./TickerLink";
import { Learnable } from "../learn/Learnable";
import { PanelState, type PanelStatus } from "./PanelState";
import { formatDate, formatDuration, formatMoney, formatNumber, formatPercent, MISSING, parseLeanDuration, plural } from "../lib/format";
import { BEST_WHILE_OPEN, LAST_CLOSE_HOVER, NOT_RECORDED_HOVER, WORST_WHILE_OPEN } from "../lib/measures";
import { restatedLotWords, shareCount } from "../lib/splitWords";

/** A figure of a lot held through a split: underlined, and its hover says what it was bought as (#1499). */
function Restated({ lot, children }: { lot: ClosedTradeItem; children: string }) {
  const words = restatedLotWords(lot);
  return words ? <span className="underline decoration-dotted underline-offset-2" title={words}>{children}</span> : <>{children}</>;
}

type ViewTab = "closed" | "open";
type SortKey = "time" | "symbol" | "profit_loss" | "return_pct" | "duration";
type ClosedFilterMode = "all" | "wins" | "losses";
type OpenFilterMode = "all" | "gains" | "drawdowns" | "unpriced";

/**
 * What the open rows count (#598): purchase lots still held, not positions. A position built by
 * several buys holds several lots; sales use the oldest shares first, as LEAN matches them.
 */
export function openLotsWords(lots: number, positions: number): string {
  return `${plural(lots, "purchase lot")} still held in ${plural(positions, "position")}; sales use the oldest shares first`;
}

/**
 * The closed trades' win rate in words (#577): wins of closed trades, by closed trade before fees,
 * as LEAN marks a trade a win (profit above $0 before fees). LEAN closes a trade each time a fill
 * reduces a position (fill to fill, oldest shares first), so a trim closes one too. When only part
 * of the run's trades are loaded it says so.
 */
export function closedWinRateWords(wins: number, loaded: number, total?: number | null): string {
  const pct = formatPercent(loaded ? wins / loaded : 0, { digits: 0 });
  const ofWhat =
    total != null && total > loaded ? `${formatNumber(loaded)} loaded of ${plural(total, "closed trade")}` : plural(loaded, "closed trade");
  // Never "win rate" alone here: that name is the closing-fill figure (#866, ADR 0089 rule 4).
  return `${formatNumber(wins)} of ${ofWhat} made money before fees (${pct})`;
}

/** A trade's money with its sign written one way everywhere (#688 review, #1003): `+$1,234.50`, `−$1,654.05`, `$0.00`. */
export function signedMoney(value: number): string {
  return formatMoney(value, { digits: 2, sign: "always" });
}

const price = (v: number) => formatMoney(v, { digits: 2 });

/** An open lot with a gain to show. One that can't be priced counts as neither in profit nor in drawdown. */
export const lotPriced = (t: ClosedTradeItem): t is ClosedTradeItem & { profit_loss: number } => t.profit_loss != null;

/** The date of an open lot's last close when it is older than the run's last session, else null. */
export function olderCloseDay(t: ClosedTradeItem): string | null {
  return t.current_price != null && t.current_price_on_last_session === false && t.current_price_session
    ? formatDate(t.current_price_session)
    : null;
}

/** What hovering an open lot's last close says: why it has none, or that its close is an older one. */
export function lastCloseHover(t: ClosedTradeItem): string | undefined {
  if (t.current_price == null) return t.current_price_reason ?? undefined;
  const day = olderCloseDay(t);
  return day ? `${LAST_CLOSE_HOVER} The run has no bar for it after ${day}.` : LAST_CLOSE_HOVER;
}

/** What hovering an open lot's missing gain or return says: the served reason, never the last close's own hover. */
export function gainHover(t: ClosedTradeItem): string | undefined {
  if (t.profit_loss != null && t.return_pct != null) return undefined;
  return t.profit_loss_reason ?? (t.current_price == null ? t.current_price_reason ?? undefined : undefined);
}

/** The open lots' total: the priced lots' sum and how many aren't in it; a dash when none is priced. */
export function openTotalWords(pricedSum: number, priced: number, unpriced: number): string {
  if (!priced) return MISSING;
  return unpriced ? `${signedMoney(pricedSum)} (${plural(unpriced, "lot")} not priced)` : signedMoney(pricedSum);
}

/** The colour of a gain or loss; neutral when it isn't known. */
const gainColour = (value: number | null | undefined, gain: string, loss: string) =>
  value == null ? "text-ink-muted" : value >= 0 ? gain : loss;
/** The recorded day of a trade's time, as the page writes dates. The time is the fill's UTC time, whose date is the US session's. */
const tradeDay = (time: string | null | undefined) => (time ? formatDate(time.slice(0, 10)) : MISSING);
const tradeReturn = (fraction: number) => formatPercent(fraction, { sign: "always" });
/** How long a closed trade was held, from LEAN's "days.hours:minutes:seconds". */
const heldFor = (duration: string | undefined) => {
  const seconds = parseLeanDuration(duration);
  return seconds == null ? MISSING : formatDuration({ seconds });
};

/** A trade row's value for Learn mode: its recorded side, size, entry, exit and result. */
function tradeValue(t: ClosedTradeItem, closed: boolean): string {
  const entry = `${t.direction} ${formatNumber(Math.abs(t.quantity))} ${t.symbol}, entry ${price(t.entry_price)} on ${tradeDay(t.entry_time)}`;
  if (!closed || t.exit_price == null) return entry;
  return `${entry}, exit ${price(t.exit_price)}${t.exit_time ? ` on ${tradeDay(t.exit_time)}` : ""}${t.profit_loss != null ? `, ${signedMoney(t.profit_loss)}` : ""}`;
}

export function ClosedTradesTable({
  trades,
  openTrades = [],
  total,
  totalReason,
  openTotal,
  status,
  onSelectTrade,
  chartOrigin = null,
}: {
  trades: ClosedTradeItem[];
  openTrades?: ClosedTradeItem[];
  /** The run's closed-trade count; null when the run didn't record it (#1486): unknown, never 0. */
  total?: number | null;
  /** The served sentence that says why the count isn't known. */
  totalReason?: string | null;
  openTotal?: number;
  /** The data's load state (#1000): loading, failed or refused shows here; empty is drawn below. */
  status?: PanelStatus;
  onSelectTrade?: (trade: ClosedTradeItem) => void;
  /** The run's strategy, named by each ticker's chart link (issue #473). */
  chartOrigin?: ChartOrigin | null;
}) {
  const [activeTab, setActiveTab] = useState<ViewTab>("closed");
  const [search, setSearch] = useState("");
  const [closedFilterMode, setClosedFilterMode] = useState<ClosedFilterMode>("all");
  const [openFilterMode, setOpenFilterMode] = useState<OpenFilterMode>("all");
  const [sortKey, setSortKey] = useState<SortKey>("time");
  const [sortDesc, setSortDesc] = useState(true);

  // Closed metrics
  const winCount = useMemo(() => trades.filter((t) => t.is_win).length, [trades]);
  const lossCount = useMemo(() => trades.filter((t) => !t.is_win).length, [trades]);

  // Open metrics: each row is a purchase lot still held; a position can hold several (#598).
  const openPositions = useMemo(() => new Set(openTrades.map((t) => t.symbol)).size, [openTrades]);
  // A lot that can't be priced is in neither count and adds nothing to the total (#1494).
  const pricedLots = useMemo(() => openTrades.filter(lotPriced), [openTrades]);
  const openGainCount = useMemo(() => pricedLots.filter((t) => t.profit_loss >= 0).length, [pricedLots]);
  const openLossCount = pricedLots.length - openGainCount;
  const openUnpricedCount = openTrades.length - pricedLots.length;
  const totalOpenPnL = useMemo(() => pricedLots.reduce((acc, t) => acc + t.profit_loss, 0), [pricedLots]);

  const currentList = activeTab === "closed" ? trades : openTrades;
  // #1486: an unknown count is not an empty log; the closed view says why in place of its table.
  const countUnknown = total === null;
  const closedNotRecorded = countUnknown && activeTab === "closed";

  const filtered = useMemo(() => {
    let list = [...currentList];
    if (search.trim()) {
      const q = search.trim().toUpperCase();
      list = list.filter((t) => t.symbol.toUpperCase().includes(q));
    }

    if (activeTab === "closed") {
      if (closedFilterMode === "wins") {
        list = list.filter((t) => t.is_win);
      } else if (closedFilterMode === "losses") {
        list = list.filter((t) => !t.is_win);
      }
    } else {
      if (openFilterMode === "gains") {
        list = list.filter((t) => lotPriced(t) && t.profit_loss >= 0);
      } else if (openFilterMode === "drawdowns") {
        list = list.filter((t) => lotPriced(t) && t.profit_loss < 0);
      } else if (openFilterMode === "unpriced") {
        list = list.filter((t) => !lotPriced(t));
      }
    }

    list.sort((a, b) => {
      let vA: any = a[sortKey as keyof ClosedTradeItem];
      let vB: any = b[sortKey as keyof ClosedTradeItem];
      if (sortKey === "time") {
        const tA = activeTab === "closed" ? (a.exit_time || a.entry_time) : a.entry_time;
        const tB = activeTab === "closed" ? (b.exit_time || b.entry_time) : b.entry_time;
        vA = new Date(tA || 0).getTime() || 0;
        vB = new Date(tB || 0).getTime() || 0;
      }
      // An unknown gain or return sorts last, whichever way the column runs.
      if (vA == null || vB == null) return vA == null ? (vB == null ? 0 : 1) : -1;
      if (vA < vB) return sortDesc ? 1 : -1;
      if (vA > vB) return sortDesc ? -1 : 1;
      return 0;
    });

    return list;
  }, [currentList, search, activeTab, closedFilterMode, openFilterMode, sortKey, sortDesc]);

  const handleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDesc(!sortDesc);
    } else {
      setSortKey(key);
      setSortDesc(true);
    }
  };

  if (status && status.kind !== "ready" && status.kind !== "empty") {
    return (
      <div className="mb-4 rounded border border-line bg-surface">
        <PanelState size="inline" testId="trade-log-state" status={status} />
      </div>
    );
  }

  if (trades.length === 0 && openTrades.length === 0 && !countUnknown) {
    return null;
  }

  return (
    <section className="mb-4">
      {/* Top Header: Primary Tabs (Closed vs Open) + Subfilters + Search */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line/60 pb-2">
        {/* Left: View Tabs */}
          <div className="flex flex-wrap items-center gap-2">
          <Tabs value={activeTab} onValueChange={(value) => setActiveTab(value as ViewTab)}>
            <TabsList className="h-9">
            <TabsTrigger value="closed" className="gap-1.5 px-3 text-xs">
              <span>Closed Trades</span>
              <span
                data-testid="closed-trades-count"
                className="rounded-full bg-surface-sunk px-1.5 py-0.2 font-mono text-[10px] text-ink-faint"
                title={countUnknown ? NOT_RECORDED_HOVER : undefined}
              >
                {countUnknown ? MISSING : total ?? trades.length}
              </span>
            </TabsTrigger>

            <TabsTrigger value="open" className="gap-1.5 px-3 text-xs">
              <span className="relative flex h-2 w-2">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75"></span>
                <span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-500"></span>
              </span>
              <span>Open lots</span>
              <span className="rounded-full bg-surface-sunk px-1.5 py-0.2 font-mono text-[10px] text-ink-faint">
                {openTotal ?? openTrades.length}
              </span>
            </TabsTrigger>
            </TabsList>
          </Tabs>

          {/* Subfilters */}
          {activeTab === "closed" && !countUnknown ? (
            <div className="flex gap-1 rounded bg-surface-sunk p-0.5 text-[10px]">
              <Button
                type="button"
                onClick={() => setClosedFilterMode("all")}
                variant={closedFilterMode === "all" ? "secondary" : "ghost"}
                size="sm"
                className="h-8 px-2 text-xs"
              >
                All ({trades.length})
              </Button>
              <Button
                type="button"
                onClick={() => setClosedFilterMode("wins")}
                variant={closedFilterMode === "wins" ? "secondary" : "ghost"}
                size="sm"
                className="h-8 px-2 text-xs text-emerald-500"
              >
                Wins ({winCount})
              </Button>
              <Button
                type="button"
                onClick={() => setClosedFilterMode("losses")}
                variant={closedFilterMode === "losses" ? "secondary" : "ghost"}
                size="sm"
                className="h-8 px-2 text-xs text-rose-500"
              >
                Losses ({lossCount})
              </Button>
            </div>
          ) : null}
          {activeTab === "closed" && trades.length ? (
            <span data-testid="closed-trades-win-rate" className="text-[10.5px] text-ink-muted">
              {closedWinRateWords(winCount, trades.length, total)}
            </span>
          ) : null}
          {activeTab !== "closed" ? (
            <div className="flex flex-wrap items-center gap-2">
              <div className="flex flex-wrap gap-1 rounded bg-surface-sunk p-0.5 text-[10px]">
                <Button
                  type="button"
                  onClick={() => setOpenFilterMode("all")}
                  variant={openFilterMode === "all" ? "secondary" : "ghost"}
                  size="sm"
                  className="h-8 px-2 text-xs"
                >
                  All lots ({openTrades.length})
                </Button>
                <Button
                  type="button"
                  onClick={() => setOpenFilterMode("gains")}
                  variant={openFilterMode === "gains" ? "secondary" : "ghost"}
                  size="sm"
                  className="h-8 px-2 text-xs text-emerald-500"
                >
                  In profit ({openGainCount})
                </Button>
                <Button
                  type="button"
                  onClick={() => setOpenFilterMode("drawdowns")}
                  variant={openFilterMode === "drawdowns" ? "secondary" : "ghost"}
                  size="sm"
                  className="h-8 px-2 text-xs text-rose-500"
                >
                  In drawdown ({openLossCount})
                </Button>
                {openUnpricedCount > 0 ? (
                  <Button
                    type="button"
                    onClick={() => setOpenFilterMode("unpriced")}
                    variant={openFilterMode === "unpriced" ? "secondary" : "ghost"}
                    size="sm"
                    className="h-8 px-2 text-xs text-ink-muted"
                  >
                    Not priced ({openUnpricedCount})
                  </Button>
                ) : null}
              </div>

              <div className="rounded border border-line bg-surface px-2 py-0.5 text-[10.5px]">
                <span className="text-ink-muted">Unrealized profit/loss: </span>
                <span
                  data-testid="open-lots-total"
                  className={`font-mono font-bold ${gainColour(pricedLots.length ? totalOpenPnL : null, "text-emerald-400", "text-rose-400")}`}
                >
                  {openTotalWords(totalOpenPnL, pricedLots.length, openUnpricedCount)}
                </span>
              </div>
              <span data-testid="open-lots-words" className="text-[10.5px] text-ink-muted">
                {openLotsWords(openTotal ?? openTrades.length, openPositions)}
              </span>
            </div>
          ) : null}
        </div>

        {/* Right: Search Filter */}
        <Input
          type="search"
          placeholder="Filter ticker (e.g. SOLS, MU)…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          aria-label="Filter trades by ticker"
          className="h-9 w-full text-xs sm:w-64"
        />
      </div>

      {closedNotRecorded ? (
        <p data-testid="closed-trades-not-recorded" className="mt-2 rounded border border-line bg-surface p-4 text-center text-[12px] text-ink-muted">
          {totalReason}
        </p>
      ) : (
      <>
      {/* Trades Table */}
      <div className="mt-2 space-y-2 md:hidden">
        <div className="flex items-center gap-2">
          <Select value={sortKey} onValueChange={(value) => setSortKey(value as SortKey)}>
            <SelectTrigger aria-label="Sort trades by" className="min-w-0 flex-1">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="time">Date</SelectItem>
              <SelectItem value="symbol">Symbol</SelectItem>
              <SelectItem value="profit_loss">Profit / loss</SelectItem>
              <SelectItem value="return_pct">Return</SelectItem>
              <SelectItem value="duration">Time held</SelectItem>
            </SelectContent>
          </Select>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setSortDesc((descending) => !descending)}
            aria-label="Reverse sort order"
          >
            {sortDesc ? "Descending" : "Ascending"}
          </Button>
        </div>
        {filtered.map((trade, index) => {
          const displayDate = activeTab === "closed"
            ? trade.exit_time?.slice(0, 10) || "—"
            : trade.entry_time?.slice(0, 10) || "—";
          const gainClass = gainColour(trade.profit_loss, "text-emerald-500", "text-rose-500");
          const isLong = trade.direction.toLowerCase() === "buy" || trade.direction.toLowerCase() === "long";
          // An open lot's price is its last close or nothing: never its entry price (#1494).
          const targetPx = activeTab === "closed" ? trade.exit_price ?? 0 : trade.current_price ?? null;
          const olderDay = activeTab === "closed" ? null : olderCloseDay(trade);
          const side = isLong ? "LONG" : "SHORT";
          return (
            <Learnable key={trade.id || index} topic="glossary:trade" id={`trade-card:${trade.symbol}`} value={tradeValue(trade, activeTab === "closed")}>
            <Card data-testid={`trade-card-${trade.id || index}`} className="space-y-3 p-3 shadow-none">
              <div className="flex min-w-0 items-start justify-between gap-2">
                <div className="min-w-0">
                  <TickerLink
                    ticker={trade.symbol}
                    asOf={displayDate === "—" ? null : displayDate}
                    from={chartOrigin}
                    onOpen={onSelectTrade ? () => onSelectTrade(trade) : undefined}
                    className="block truncate text-sm font-semibold"
                  />
                  <div className="text-xs text-muted-foreground">{tradeDay(activeTab === "closed" ? trade.exit_time : trade.entry_time)}</div>
                </div>
                <Badge variant={isLong ? "info" : "secondary"} className="shrink-0">{side}</Badge>
              </div>
              <div className="grid grid-cols-2 gap-x-3 gap-y-2 text-xs">
                <span className="text-muted-foreground" title={activeTab === "closed" ? undefined : LAST_CLOSE_HOVER}>
                  {activeTab === "closed" ? "Exit price" : "Last close"}
                </span>
                <span className="text-right tabular-nums" title={activeTab === "closed" ? undefined : lastCloseHover(trade)}>
                  {targetPx == null ? MISSING : price(targetPx)}
                  {olderDay ? <span className="text-muted-foreground"> {olderDay}</span> : null}
                </span>
                <span className="text-muted-foreground">Shares</span>
                <span className="text-right tabular-nums"><Restated lot={trade}>{shareCount(trade.quantity)}</Restated></span>
                <span className="text-muted-foreground">Profit/loss</span>
                <span className={`text-right font-semibold tabular-nums ${gainClass}`} title={trade.profit_loss == null ? gainHover(trade) : undefined}>
                  {trade.profit_loss == null ? MISSING : signedMoney(trade.profit_loss)}
                </span>
                <span className="text-muted-foreground">Return</span>
                <span className={`text-right tabular-nums ${gainClass}`} title={trade.return_pct == null ? gainHover(trade) : undefined}>
                  {trade.return_pct == null ? MISSING : tradeReturn(trade.return_pct)}
                </span>
                {activeTab === "closed" ? (
                  <>
                    <span className="text-muted-foreground" title={`${WORST_WHILE_OPEN} ${BEST_WHILE_OPEN}`}>Worst / best while open</span>
                    <span className="text-right tabular-nums">{trade.mae != null ? signedMoney(-Math.abs(trade.mae)) : "—"} / {trade.mfe != null ? signedMoney(trade.mfe) : "—"}</span>
                  </>
                ) : (
                  <>
                    <span className="text-muted-foreground">Status</span>
                    <span className="text-right">Active</span>
                  </>
                )}
              </div>
              <Button type="button" variant="outline" size="sm" onClick={() => onSelectTrade?.(trade)}>
                View chart
              </Button>
            </Card>
            </Learnable>
          );
        })}
        {filtered.length === 0 ? (
          <Card className="p-4 text-center text-sm text-muted-foreground shadow-none">No trades match this filter.</Card>
        ) : null}
      </div>

      <div className="mt-2 hidden rounded border border-line bg-surface md:block">
        <WorkspaceTable containerClassName="max-h-72" className="min-w-[720px] text-left text-[11px]">
          <WorkspaceTableHeader className="sticky top-0 z-10 border-b border-line bg-surface-sunk text-ink-faint">
            <WorkspaceTableRow>
              <WorkspaceTableHead
                className="cursor-pointer px-2 py-1.5 hover:text-ink"
                onClick={() => handleSort("time")}
              >
                {activeTab === "closed" ? "Exit date" : "Entry date"}{" "}
                {sortKey === "time" ? (sortDesc ? "▼" : "▲") : ""}
              </WorkspaceTableHead>
              <WorkspaceTableHead
                className="cursor-pointer px-2 py-1.5 hover:text-ink"
                onClick={() => handleSort("symbol")}
              >
                Symbol {sortKey === "symbol" ? (sortDesc ? "▼" : "▲") : ""}
              </WorkspaceTableHead>
              <WorkspaceTableHead className="px-2 py-1.5">Side</WorkspaceTableHead>
              <WorkspaceTableHead className="px-2 py-1.5">Shares</WorkspaceTableHead>
              <WorkspaceTableHead className="px-2 py-1.5">Entry price</WorkspaceTableHead>
              <WorkspaceTableHead className="px-2 py-1.5" title={activeTab === "closed" ? undefined : LAST_CLOSE_HOVER}>
                {activeTab === "closed" ? "Exit price" : "Last close"}
              </WorkspaceTableHead>
              <WorkspaceTableHead
                className="cursor-pointer px-2 py-1.5 hover:text-ink"
                onClick={() => handleSort("profit_loss")}
              >
                {activeTab === "closed" ? "Profit/loss" : "Unrealized profit/loss"}{" "}
                {sortKey === "profit_loss" ? (sortDesc ? "▼" : "▲") : ""}
              </WorkspaceTableHead>
              <WorkspaceTableHead
                className="cursor-pointer px-2 py-1.5 hover:text-ink"
                onClick={() => handleSort("return_pct")}
              >
                Return {sortKey === "return_pct" ? (sortDesc ? "▼" : "▲") : ""}
              </WorkspaceTableHead>
              {activeTab === "closed" ? (
                <>
                  <WorkspaceTableHead className="px-2 py-1.5 text-right" title={WORST_WHILE_OPEN}>Worst while open</WorkspaceTableHead>
                  <WorkspaceTableHead className="px-2 py-1.5 text-right" title={BEST_WHILE_OPEN}>Best while open</WorkspaceTableHead>
                </>
              ) : null}
              <WorkspaceTableHead
                className="cursor-pointer px-2 py-1.5 text-right hover:text-ink"
                onClick={() => handleSort("duration")}
              >
                {activeTab === "closed" ? "Held" : "Status"}{" "}
                {sortKey === "duration" ? (sortDesc ? "▼" : "▲") : ""}
              </WorkspaceTableHead>
              <WorkspaceTableHead className="px-2 py-1.5 text-center">Chart</WorkspaceTableHead>
            </WorkspaceTableRow>
          </WorkspaceTableHeader>
          <WorkspaceTableBody>
            {filtered.map((t, idx) => {
              const displayDate =
                activeTab === "closed"
                  ? t.exit_time ? t.exit_time.slice(0, 10) : "—"
                  : t.entry_time ? t.entry_time.slice(0, 10) : "—";
              const gainClass = gainColour(t.profit_loss, "text-emerald-400", "text-rose-400");
              const isLong =
                t.direction.toLowerCase() === "buy" ||
                t.direction.toLowerCase() === "long";
              // An open lot's price is its last close or nothing: never its entry price (#1494).
              const targetPx = activeTab === "closed" ? t.exit_price ?? 0 : t.current_price ?? null;
              const olderDay = activeTab === "closed" ? null : olderCloseDay(t);

              return (
                <Learnable key={t.id || idx} topic="glossary:trade" id={`trade:${t.symbol}`} value={tradeValue(t, activeTab === "closed")}>
                <WorkspaceTableRow
                  onClick={() => onSelectTrade?.(t)}
                  className="border-t border-line/60 transition-colors hover:bg-surface-sunk/50 cursor-pointer"
                >
                  <WorkspaceTableCell className="whitespace-nowrap px-2 py-1 text-[10px] text-ink-muted">
                    {tradeDay(activeTab === "closed" ? t.exit_time : t.entry_time)}
                  </WorkspaceTableCell>
                  <WorkspaceTableCell className="px-2 py-1 font-mono font-bold text-ink">
                    <TickerLink
                      ticker={t.symbol}
                      asOf={displayDate === "—" ? null : displayDate}
                      from={chartOrigin}
                      onOpen={onSelectTrade ? () => onSelectTrade(t) : undefined}
                    />
                  </WorkspaceTableCell>
                  <WorkspaceTableCell className="px-2 py-1">
                    <span
                      className={`inline-block rounded px-1.5 py-0.5 font-mono text-[9px] font-bold uppercase ${
                        isLong
                          ? "bg-sky-500/15 text-sky-400 border border-sky-500/30"
                          : "bg-purple-500/15 text-purple-400 border border-purple-500/30"
                      }`}
                    >
                      {isLong ? "LONG" : "SHORT"}
                    </span>
                  </WorkspaceTableCell>
                  <WorkspaceTableCell className="px-2 py-1 tabular-nums text-ink-muted">
                    <Restated lot={t}>{shareCount(t.quantity)}</Restated>
                  </WorkspaceTableCell>
                  <WorkspaceTableCell className="px-2 py-1 tabular-nums text-ink">
                    <Restated lot={t}>{price(t.entry_price)}</Restated>
                  </WorkspaceTableCell>
                  <WorkspaceTableCell
                    data-testid={activeTab === "closed" ? undefined : `open-lot-last-close-${t.id}`}
                    className={`whitespace-nowrap px-2 py-1 tabular-nums ${targetPx == null ? "text-ink-muted" : "text-ink"}`}
                    title={activeTab === "closed" ? undefined : lastCloseHover(t)}
                  >
                    {targetPx == null ? MISSING : price(targetPx)}
                    {olderDay ? <span className="text-[10px] text-ink-muted"> {olderDay}</span> : null}
                  </WorkspaceTableCell>
                  <WorkspaceTableCell
                    className={`px-2 py-1 font-mono font-semibold tabular-nums ${gainClass}`}
                    title={t.profit_loss == null ? gainHover(t) : undefined}
                  >
                    {t.profit_loss == null ? MISSING : signedMoney(t.profit_loss)}
                  </WorkspaceTableCell>
                  <WorkspaceTableCell
                    className={`px-2 py-1 font-mono font-medium tabular-nums ${gainClass}`}
                    title={t.return_pct == null ? gainHover(t) : undefined}
                  >
                    {t.return_pct == null ? MISSING : tradeReturn(t.return_pct)}
                  </WorkspaceTableCell>
                  {activeTab === "closed" ? (
                    <>
                      <WorkspaceTableCell className="px-2 py-1 text-right font-mono text-[10px] tabular-nums text-rose-400/80">
                        {t.mae != null ? signedMoney(-Math.abs(t.mae)) : "—"}
                      </WorkspaceTableCell>
                      <WorkspaceTableCell className="px-2 py-1 text-right font-mono text-[10px] tabular-nums text-emerald-400/80">
                        {t.mfe != null ? signedMoney(t.mfe) : "—"}
                      </WorkspaceTableCell>
                    </>
                  ) : null}
                  <WorkspaceTableCell className="px-2 py-1 text-right font-mono text-[10px]">
                    {activeTab === "closed" ? (
                      <span className="text-ink-faint">
                        {heldFor(t.duration)}
                      </span>
                    ) : (
                      <span className="inline-block rounded border border-emerald-500/30 bg-emerald-500/15 px-1.5 py-0.5 text-[9px] font-bold text-emerald-400">
                        ACTIVE OPEN
                      </span>
                    )}
                  </WorkspaceTableCell>
                  <WorkspaceTableCell className="px-2 py-1 text-center">
                    <Button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onSelectTrade?.(t);
                      }}
                      variant="outline"
                      size="sm"
                      className="h-8 whitespace-nowrap px-2 text-xs"
                      title="View trade candlestick chart"
                    >
                      Chart
                    </Button>
                  </WorkspaceTableCell>
                </WorkspaceTableRow>
                </Learnable>
              );
            })}
          </WorkspaceTableBody>
        </WorkspaceTable>
      </div>
      </>
      )}
    </section>
  );
}
