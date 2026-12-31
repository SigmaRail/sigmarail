import { Button } from "@sb/webapp-core/components/ui/button";
import { TooltipProvider } from "@sb/webapp-core/components/ui/tooltip";
import { cn } from "@sb/webapp-core/lib/utils";
import { Maximize2, X } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { formatCompactMoney, formatMoney, formatNumber, formatPercent, formatVolume } from "../../lib/format";
import type { ChartRangePreset } from "../../lib/chartSettings";
import type { ChartCandlePoint } from "../../types";
import { PanelState } from "../PanelState";
import { StockChartEngine } from "../workbench/StockChartEngine";

import { show, showEvRatio, showFiled, showPe, type Shown } from "./figures";
import { FigureLine, FigureTable, type FigureRow } from "./FigureTable";
import { BOXES_BESIDE_FROM, CHART_TOOLBAR, chartHeight, NAME_BESIDE_FROM, NARROW_BELOW, WIDE_FROM } from "./layout";
import { loadOpenPanels, saveOpenPanels, type ClosingPanel } from "./openPanels";
import { SnapshotHeader } from "./SnapshotHeader";
import { PanelBody, SnapshotPanel, type Closing } from "./SnapshotPanel";
import { TrendCharts, TrendViewSwitch, type TrendView } from "./TrendPanel";
import type { Header, Links, PanelContents, PanelData, PanelKey, Session, StockAndIndustry } from "./types";
import * as words from "./words";

const money = (value: number) => formatMoney(value, { digits: 2 });
const ratio = (value: number) => formatNumber(value, { digits: 1 });
const salesRatio = (value: number) => (value === 0 ? words.NEAR_ZERO : ratio(value));
const twoPlaces = (value: number) => formatNumber(value, { digits: 2 });
const whole = (value: number) => formatNumber(value);
const percent = (fraction: number) => formatPercent(fraction);
const change = (fraction: number) => formatPercent(fraction, { sign: "always" });

/** Why there is no page to show for the chosen ticker and date. */
export type PageProblem = { kind: "failed"; error: unknown } | { kind: "no_such_ticker" } | { kind: "no_prices" };

type EarlierPrices = "loading" | "failed" | null;

export type StockSnapshotProps = {
  ticker: string;
  /** The chosen date, as an ISO date. */
  date: string;
  problem?: PageProblem;
  /** Unknown until the page has loaded. */
  session: Session | null;
  header: PanelData<Header>;
  links: Links;
  prices: PanelData<ChartCandlePoint[]>;
  /** What became of the whole history's earlier prices, while the chart's range asks for them. */
  earlierPrices?: EarlierPrices;
  panels: { [Key in PanelKey]: PanelData<PanelContents[Key]> };
  /** The page shows an earlier date than the latest session, when a restated figure may not have been known. */
  earlierDate: boolean;
  initialTrendView?: TrendView;
  /** Whether the chart reads and saves the account's chart settings. */
  chartAccountSettings?: boolean;
  onTicker: (ticker: string) => void;
  onDate: (date: string) => void;
  /** The chart's range, once the account's settings are in and each time one is chosen. */
  onRange?: (range: ChartRangePreset) => void;
  onRetry: (what: PanelKey | "prices" | "earlierPrices" | "page") => void;
};

export function StockSnapshot(props: StockSnapshotProps) {
  const { ticker, date, problem, session, header, links, panels, earlierDate, onRetry } = props;
  const [page, setPage] = useState<HTMLElement | null>(null);
  const [beside, setBeside] = useState<HTMLElement | null>(null);
  const width = useSize(page, "width");
  const besideHeight = useSize(beside, "height");
  const wide = width >= WIDE_FROM;
  const narrow = width < NARROW_BELOW;
  const [expanded, setExpanded] = useState(false);
  const [trendView, setTrendView] = useState<TrendView>(props.initialTrendView ?? "quarterly");
  const [openPanels, setOpenPanels] = useState<ClosingPanel[]>(loadOpenPanels);

  const toggle = (key: ClosingPanel) => {
    const next = openPanels.includes(key) ? openPanels.filter((open) => open !== key) : [...openPanels, key];
    setOpenPanels(next);
    saveOpenPanels(next);
  };

  function panel<Key extends PanelKey>(key: Key) {
    return {
      title: words.TITLES[key],
      data: panels[key] as PanelData<PanelContents[Key]>,
      ticker,
      narrow,
      failedWhat: words.failedPanel(key, ticker),
      onRetry: () => onRetry(key),
    };
  }

  function closing<Key extends ClosingPanel>(
    key: Key,
    first: (data: PanelContents[Key]) => { shown: Shown; format: (value: number) => string },
  ): Closing {
    if (wide) return null;
    const data = panels[key] as PanelData<PanelContents[Key]>;
    return {
      open: openPanels.includes(key),
      onToggle: () => toggle(key),
      label: words.FIRST_FIGURE[key],
      figure: data.status === "ready" ? first(data.data) : null,
    };
  }

  const strength = panels.financialStrength;
  const profitability = panels.profitability;
  const restated = (panel: PanelData<{ restated: boolean }>) => panel.status === "ready" && panel.data.restated;

  const keyFacts = (
    <SnapshotPanel {...panel("keyFacts")} loadingClassName={wide ? "min-h-[184px]" : "min-h-[264px]"}>
      {(facts) => (
        <FigureTable
          tall={!wide}
          name={words.TITLES.keyFacts}
          rows={[
            { label: words.KEY_FACTS.marketCapUsd, cells: [show(facts.marketCapUsd)], format: formatCompactMoney },
            { label: words.KEY_FACTS.averageVolume50d, cells: [show(facts.averageVolume50d)], format: formatVolume },
            {
              label: words.KEY_FACTS.averageTrueRange14d,
              explain: words.EXPLAIN.average_true_range,
              cells: [show(facts.averageTrueRange14d)],
              format: percent,
            },
            { label: words.KEY_FACTS.high52wUsd, cells: [show(facts.high52wUsd)], format: money },
            { label: words.KEY_FACTS.low52wUsd, cells: [show(facts.low52wUsd)], format: money },
            { label: words.KEY_FACTS.below52wHigh, cells: [show(facts.below52wHigh)], format: percent },
            { label: words.KEY_FACTS.average50dUsd, cells: [show(facts.average50dUsd)], format: money },
            { label: words.KEY_FACTS.average200dUsd, cells: [show(facts.average200dUsd)], format: money },
          ]}
        />
      )}
    </SnapshotPanel>
  );

  const returns = (
    <SnapshotPanel {...panel("returns")} titleExplanation={words.EXPLAIN.returns} loadingClassName={wide ? "min-h-[118px]" : "min-h-[168px]"}>
      {(data) => (
        <FigureTable
          tall={!wide}
          name={words.TITLES.returns}
          beside
          columns={[words.COLUMNS.stock, words.COLUMNS.industry]}
          rows={[
            { label: words.RETURNS.days5, cells: [show(data.days5), null], format: change, tone: true },
            ...(["month1", "months3", "months6", "year1"] as const).map((key) => ({
              label: words.RETURNS[key],
              cells: [show(data[key].stock), show(data[key].industry)],
              format: change,
              tone: true,
            })),
          ]}
        />
      )}
    </SnapshotPanel>
  );

  const ratings = (
    <SnapshotPanel {...panel("ratings")} loadingClassName={wide ? "min-h-[140px]" : "min-h-[200px]"}>
      {(data) => (
        <FigureTable
          tall={!wide}
          name={words.TITLES.ratings}
          rows={(["relativeStrength", "technical", "setup", "growth", "overall", "industryGroup"] as const).map((key) => ({
            label: words.RATINGS[key],
            explain: key === "industryGroup" && earlierDate ? words.EXPLAIN.rank_then : undefined,
            cells: [show(data[key])],
            format: whole,
          }))}
        />
      )}
    </SnapshotPanel>
  );

  const valuation = (
    <SnapshotPanel {...panel("valuation")} loadingClassName={wide ? "min-h-[118px]" : "min-h-[168px]"}>
      {({ pe, ps, pb, evToEbit, evToEbitda, evUsd }) => {
        const row = (key: keyof typeof words.VALUATION, stock: Shown, { industry }: StockAndIndustry, format = ratio): FigureRow => ({
          label: words.VALUATION[key],
          cells: [stock, show(industry)],
          format,
        });
        return (
          <FigureTable
            tall={!wide}
            name={words.TITLES.valuation}
            beside
            columns={[words.COLUMNS.stock, words.COLUMNS.industry]}
            rows={[
              row("pe", showPe(pe.stock), pe),
              row("ps", show(ps.stock), ps, salesRatio),
              row("pb", show(pb.stock), pb),
              row("evToEbit", showEvRatio(evToEbit.stock, evUsd, "ebit_loss"), evToEbit),
              row("evToEbitda", showEvRatio(evToEbitda.stock, evUsd, "ebitda_loss"), evToEbitda),
            ]}
          />
        );
      }}
    </SnapshotPanel>
  );

  const profitabilityPanel = (
    <SnapshotPanel {...panel("profitability")} restated={restated(profitability)} loadingClassName={wide ? "min-h-[96px]" : narrow ? "min-h-[157px]" : "min-h-[136px]"}>
      {(data) => {
        const on = { restated: data.restated, earlierDate };
        return (
          <FigureTable
            tall={!wide}
            name={words.TITLES.profitability}
            beside
            columns={[words.COLUMNS.stock, words.COLUMNS.industry]}
            rows={(["grossMargin12m", "netMargin12m", "returnOnEquity", "returnOnInvestedCapital"] as const).map((key) => ({
              label: words.PROFITABILITY[key],
              cells: [showFiled(data[key].stock, on), showFiled(data[key].industry, on)],
              format: percent,
            }))}
          />
        );
      }}
    </SnapshotPanel>
  );

  const financialStrength = (
    <SnapshotPanel
      {...panel("financialStrength")}
      restated={restated(strength)}
      closing={closing("financialStrength", (data) => ({
        shown: showFiled(data.debtToEquity, { restated: data.restated, earlierDate }),
        format: twoPlaces,
      }))}
      loadingClassName={wide ? "min-h-[96px]" : "min-h-[136px]"}
    >
      {(data) => {
        const cell = (key: keyof typeof words.FINANCIAL_STRENGTH) => [showFiled(data[key], { restated: data.restated, earlierDate })];
        return (
          <FigureTable
            tall={!wide}
            name={words.TITLES.financialStrength}
            fill
            rows={[
              { label: words.FINANCIAL_STRENGTH.debtToEquity, cells: cell("debtToEquity"), format: twoPlaces },
              { label: words.FINANCIAL_STRENGTH.interestCover, cells: cell("interestCover"), format: ratio },
              { label: words.FINANCIAL_STRENGTH.cashUsd, cells: cell("cashUsd"), format: formatCompactMoney },
              { label: words.FINANCIAL_STRENGTH.totalDebtUsd, cells: cell("totalDebtUsd"), format: formatCompactMoney },
            ]}
          />
        );
      }}
    </SnapshotPanel>
  );

  const growth = (
    <SnapshotPanel
      {...panel("growth")}
      closing={closing("growth", (data) => ({ shown: show(data.sales.year1), format: change }))}
      loadingClassName={wide ? "min-h-[52px]" : "min-h-[114px]"}
    >
      {(data) => (
        <FigureTable
          tall={!wide}
          name={words.TITLES.growth}
          beside={wide}
          columns={[words.GROWTH.latestQuarter, words.GROWTH.year1, words.GROWTH.years5PerYear]}
          rows={(["sales", "eps"] as const).map((key) => ({
            label: words.GROWTH[key],
            cells: [show(data[key].latestQuarter), show(data[key].year1), show(data[key].years5PerYear)],
            format: change,
          }))}
        />
      )}
    </SnapshotPanel>
  );

  const owners = panels.ownership.status === "ready" && panels.ownership.data.institutions.state === "known" ? panels.ownership.data : null;
  const ownership = (
    <SnapshotPanel
      {...panel("ownership")}
      note={owners?.quarterEnd ? words.quarterEnding(owners.quarterEnd) : null}
      closing={closing("ownership", (data) => ({ shown: show(data.institutions), format: whole }))}
      loadingClassName={wide ? "min-h-[28px]" : "min-h-[72px]"}
    >
      {(data) => {
        const rows: FigureRow[] = [
          { label: words.OWNERSHIP.institutions, cells: [show(data.institutions)], format: whole },
          { label: words.OWNERSHIP.changeOnQuarter, cells: [show(data.changeOnQuarter)], format: change },
        ];
        return wide ? <FigureLine name={words.TITLES.ownership} rows={rows} /> : <FigureTable tall name={words.TITLES.ownership} rows={rows} />;
      }}
    </SnapshotPanel>
  );

  const trend = (
    <SnapshotPanel
      {...panel("trend")}
      action={<TrendViewSwitch view={trendView} onView={setTrendView} />}
      loadingClassName={wide ? "min-h-[190px]" : narrow ? "min-h-[374px]" : "min-h-[360px]"}
    >
      {(data) => <TrendCharts trend={data} view={trendView} ticker={ticker} wide={wide} />}
    </SnapshotPanel>
  );

  const chart = (
    <ChartPanel
      ticker={ticker}
      sessionDate={session?.date ?? date}
      prices={props.prices}
      earlierPrices={props.earlierPrices ?? null}
      wide={wide}
      narrow={narrow}
      besideHeight={besideHeight}
      expanded={expanded}
      accountSettings={props.chartAccountSettings ?? true}
      onExpand={setExpanded}
      onRange={props.onRange}
      onRetry={onRetry}
    />
  );

  return (
    <TooltipProvider>
      <div ref={setPage} data-form={wide ? "wide" : "medium"} className="flex w-full min-w-0 flex-col gap-3 bg-surface text-ink">
        {expanded && !problem ? null : (
          <SnapshotHeader
            ticker={ticker}
            date={date}
            session={problem ? null : session}
            header={!problem && header.status === "ready" ? header.data : null}
            links={problem ? null : links}
            earlierDate={earlierDate}
            loading={!problem && header.status === "loading"}
            narrow={narrow}
            twoLines={!narrow && width < NAME_BESIDE_FROM}
            boxesBeside={width >= BOXES_BESIDE_FROM}
            onTicker={props.onTicker}
            onDate={props.onDate}
          />
        )}
        {problem ? (
          <Problem problem={problem} ticker={ticker} date={date} onRetry={() => onRetry("page")} />
        ) : (
          <>
            {/* The chart keeps its place in the tree, so neither form nor expanding rebuilds it. */}
            <div className={cn("grid min-w-0 gap-3", wide && !expanded && "grid-cols-[minmax(0,1fr)_340px] items-start")}>
              {chart}
              {wide && !expanded ? (
                <div ref={setBeside} className="flex flex-col gap-2">
                  {keyFacts}
                  {returns}
                  {ratings}
                </div>
              ) : null}
            </div>
            {expanded ? null : wide ? (
              <>
                {trend}
                <div className="grid grid-cols-2 gap-3">
                  {valuation}
                  {profitabilityPanel}
                  {financialStrength}
                  <div className="flex flex-col gap-3">
                    {growth}
                    {ownership}
                  </div>
                </div>
              </>
            ) : (
              <>
                <div className={cn("grid gap-3", !narrow && "grid-cols-2")}>
                  {keyFacts}
                  {ratings}
                </div>
                {returns}
                {trend}
                {valuation}
                {profitabilityPanel}
                {financialStrength}
                {growth}
                {ownership}
              </>
            )}
          </>
        )}
      </div>
    </TooltipProvider>
  );
}

function Problem({ problem, ticker, date, onRetry }: { problem: PageProblem; ticker: string; date: string; onRetry: () => void }) {
  if (problem.kind === "failed") {
    return <PanelState className="min-h-40 [&_button]:h-11" status={{ kind: "failed", what: ticker, error: problem.error, onRetry }} />;
  }
  const text = problem.kind === "no_such_ticker" ? words.noSuchTicker(ticker) : words.noPrices(ticker, date);
  return (
    <div className="flex min-h-40 items-center justify-center text-[13px]">
      <PanelState size="inline" status={{ kind: "empty", text }} />
    </div>
  );
}

// One reference each, so a new render, such as the pointer moving over a bar, doesn't rebuild the chart and end a drag.
const ignoreDate = () => {};
const NONE: never[] = [];

function ChartPanel({
  ticker,
  sessionDate,
  prices,
  earlierPrices,
  wide,
  narrow,
  besideHeight,
  expanded,
  accountSettings,
  onExpand,
  onRange,
  onRetry,
}: {
  ticker: string;
  sessionDate: string;
  prices: PanelData<ChartCandlePoint[]>;
  earlierPrices: EarlierPrices;
  wide: boolean;
  /** Expand shows as its icon, so the controls keep to one row. */
  narrow: boolean;
  besideHeight: number;
  expanded: boolean;
  accountSettings: boolean;
  onExpand: (expanded: boolean) => void;
  onRange?: (range: ChartRangePreset) => void;
  onRetry: (what: "prices" | "earlierPrices") => void;
}) {
  const retryEarlier = () => onRetry("earlierPrices");
  const panel = useRef<HTMLElement>(null);
  const windowHeight = useWindowHeight();
  const [top, setTop] = useState(0);
  const scrolledTo = useRef<number | null>(null);
  const expand = () => {
    // Read before expanding: the page is then shorter, and the browser moves it up.
    if (panel.current) scrolledTo.current = scrollerOf(panel.current).scrollTop;
    onExpand(true);
  };
  useLayoutEffect(() => {
    if (!panel.current || scrolledTo.current === null) return;
    const scroller = scrollerOf(panel.current);
    scroller.scrollTop = expanded ? 0 : scrolledTo.current;
    if (!expanded) scrolledTo.current = null;
  }, [expanded]);
  // Expanded, the chart runs from its place on the unscrolled page, below the app's headers, to the bottom of the window.
  useLayoutEffect(() => {
    if (!expanded || !panel.current) return;
    setTop(panel.current.getBoundingClientRect().top + scrollerOf(panel.current).scrollTop);
  }, [expanded, windowHeight]);
  useEffect(() => {
    if (!expanded) return;
    const close = (event: KeyboardEvent) => event.key === "Escape" && onExpand(false);
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [expanded, onExpand]);

  const height = expanded
    ? Math.max(chartHeight({ wide, windowHeight, besideHeight: 0 }), windowHeight - top - CHART_TOOLBAR - 16)
    : chartHeight({ wide, windowHeight, besideHeight });
  return (
    <section ref={panel} aria-label={ticker} className="min-w-0">
      {prices.status === "ready" ? (
        <StockChartEngine
          className="h-auto rounded bg-surface-raised"
          ticker={ticker}
          accountSettings={accountSettings}
          frame={{
            height,
            tight: narrow,
            onRange,
            notice: earlierPrices ? (
              <PanelState
                size="inline"
                className="[&_button]:h-11"
                status={
                  earlierPrices === "loading"
                    ? { kind: "loading", what: words.loadingEarlier(ticker), elapsed: false, onRetry: retryEarlier }
                    : { kind: "failed", what: words.failedEarlier(ticker), error: null, onRetry: retryEarlier }
                }
              />
            ) : null,
            action: (
              <Button
                type="button"
                variant="outline"
                size="sm"
                aria-pressed={expanded}
                aria-label={words.CHART.expand}
                onClick={() => (expanded ? onExpand(false) : expand())}
                className={cn("ml-auto h-11 gap-1.5 text-xs", expanded || narrow ? "w-11 px-0" : "px-3")}
              >
                {expanded ? (
                  <X aria-hidden="true" className="h-4 w-4" />
                ) : (
                  <>
                    <Maximize2 aria-hidden="true" className="h-3.5 w-3.5" />
                    {narrow ? null : words.CHART.expand}
                  </>
                )}
              </Button>
            ),
          }}
          candles={prices.data}
          quarterlyGrowth={NONE}
          earningsEvents={NONE}
          screenAsOfDate={sessionDate}
          inspectedDate={sessionDate}
          onSelectDate={ignoreDate}
          revealFuture={false}
        />
      ) : (
        <div className="flex flex-col rounded border border-line bg-surface-raised" style={{ height: height + CHART_TOOLBAR }}>
          <PanelBody data={prices} ticker={ticker} failedWhat={words.failedChart(ticker)} onRetry={() => onRetry("prices")}>
            {() => null}
          </PanelBody>
        </div>
      )}
    </section>
  );
}

/** What scrolls the page: the app's content area, or the window where nothing around the page scrolls. */
function scrollerOf(node: HTMLElement): Element {
  for (let around = node.parentElement; around; around = around.parentElement) {
    if (/auto|scroll/.test(getComputedStyle(around).overflowY)) return around;
  }
  return document.scrollingElement ?? document.documentElement;
}

function useSize(node: HTMLElement | null, side: "width" | "height"): number {
  const [size, setSize] = useState(0);
  useLayoutEffect(() => {
    if (!node) return;
    const measure = () => setSize(node.getBoundingClientRect()[side]);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, [node, side]);
  return size;
}

/**
 * The window's height as the page is laid out. `innerHeight` also counts a phone browser zooming out
 * to fit a page still as wide as before it was turned, and no event follows when that zoom ends.
 */
const layoutHeight = () => document.documentElement.clientHeight;

function useWindowHeight(): number {
  const [height, setHeight] = useState(layoutHeight);
  useEffect(() => {
    const measure = () => setHeight(layoutHeight());
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, []);
  return height;
}
