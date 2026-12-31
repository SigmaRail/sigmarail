import type { StockBar, StockSummary } from "../../api/stockSummary";
import type { ChartCandlePoint } from "../../types";

import type { StockSnapshotProps } from "./StockSnapshot";
import type { Figure, PanelData, Session, StockAndIndustry, TrendPeriod, TrendSeries } from "./types";

type Part = keyof StockSummary;
type Served = Pick<StockSnapshotProps, "problem" | "session" | "header" | "links" | "panels" | "earlierDate">;
type Nullable<T> = T | null | undefined;

const known = (value: Nullable<number>): Figure => (value == null ? { state: "unknown" } : { state: "known", value });
/** A share of 100, as the fraction the page takes. */
const percent = (value: Nullable<number>) => known(value == null ? null : value / 100);
/** No field for it is served yet. Each one, and what will serve it, is listed on issue #1344. */
const NOT_SERVED: Figure = { state: "not_available" };
const alone = (stock: Figure): StockAndIndustry => ({ stock, industry: NOT_SERVED });
const NEITHER = alone(NOT_SERVED);

/** A session's date and prices, and a filing's dates, are never null in the tables they come from. */
type Always<T, Keys extends keyof T> = Omit<T, Keys> & { [Key in Keys]-?: NonNullable<T[Key]> };

export function candles(bars: StockBar[]): ChartCandlePoint[] {
  return (bars as Always<StockBar, "date" | "open" | "high" | "low" | "close" | "volume">[]).map((bar) => ({
    time: bar.date,
    open: bar.open,
    high: bar.high,
    low: bar.low,
    close: bar.close,
    volume: bar.volume,
    ema21: bar.ema21d,
    sma50: bar.sma50d,
    sma200: bar.sma200d,
    rs_line: bar.spyClose == null ? null : bar.close / bar.spyClose,
    spy_close: bar.spyClose,
    is_future: false,
  }));
}

type Period = Pick<NonNullable<StockSummary["years"]>[number], "reportperiod" | "datekey" | "revenueusd" | "epsdilUsd">;
const period = (served: Period): TrendPeriod => {
  const { reportperiod, datekey } = served as Always<Period, "reportperiod" | "datekey">;
  return { periodEnd: reportperiod, filed: datekey, salesUsd: served.revenueusd ?? null, epsUsd: served.epsdilUsd ?? null };
};
const series = <P>(periods: P[]): TrendSeries<P> => (periods.length ? { state: "known", periods } : { state: "unknown" });

/** Why the page shows another session than the one a person would expect. */
function sessionOf({ asOfDate, requestedAsOfDate, availabilityStatus }: StockSummary, earlierDate: boolean): Session | null {
  if (!asOfDate) return null;
  if (availabilityStatus === "prior_available" && requestedAsOfDate) {
    return { date: asOfDate, gap: { kind: "not_on_date", asked: requestedAsOfDate } };
  }
  return { date: asOfDate, gap: availabilityStatus === "latest_available" && earlierDate ? { kind: "stopped" } : null };
}

/** The page's facts from its request. `fetching`: an answer is on its way, so what is missing hasn't failed. */
export function fromSummary(summary: StockSummary | undefined, fetching: boolean): Served {
  /** A panel drawn from `parts`: it fails when any of them did. */
  function panel<T>(parts: Part[], draw: (served: { [Key in Part]-?: NonNullable<StockSummary[Key]> }) => T): PanelData<T> {
    if (summary && parts.every((part) => summary[part] != null)) {
      return { status: "ready", data: draw(summary as { [Key in Part]-?: NonNullable<StockSummary[Key]> }) };
    }
    // The panel's own words already say what didn't load.
    return fetching ? { status: "loading" } : { status: "failed", error: null };
  }

  const { asOfDate, latestLoadedDate } = summary ?? {};
  const earlierDate = !!asOfDate && !!latestLoadedDate && asOfDate < latestLoadedDate;
  return {
    problem: summary && !asOfDate ? { kind: summary.latestAvailableDate ? "no_prices" : "no_such_ticker" } : undefined,
    session: summary ? sessionOf(summary, earlierDate) : null,
    earlierDate,
    header: panel(["names", "price"], ({ names, price }) => ({
      company: names.companyName ?? null,
      sector: names.sector ?? null,
      industry: names.industry ?? null,
      exchange: names.exchange ?? null,
      priceUsd: price.close ?? null,
    })),
    links: {
      exchange: summary?.names?.exchange ?? null,
      listing: panel(["listing"], ({ listing }) => listing),
    },
    panels: {
      keyFacts: panel(["price", "valuation"], ({ price, valuation }) => ({
        // Served in millions of dollars.
        marketCapUsd: known(valuation.marketcap == null ? null : valuation.marketcap * 1e6),
        averageVolume50d: known(price.avgVol50d),
        averageTrueRange14d: percent(price.atr14Pct),
        high52wUsd: known(price.high52w),
        low52wUsd: known(price.low52w),
        below52wHigh: percent(price.priceVs52wHigh == null ? null : 100 - price.priceVs52wHigh),
        average50dUsd: known(price.sma50d),
        average200dUsd: known(price.sma200d),
      })),
      returns: panel(["strength"], ({ strength }) => ({
        days5: known(strength.perf5d),
        month1: alone(known(strength.perf1m)),
        months3: alone(known(strength.perf3m)),
        months6: alone(known(strength.perf6m)),
        year1: alone(known(strength.perf1y)),
      })),
      ratings: panel(["ratings", "strength"], ({ ratings, strength }) => ({
        relativeStrength: known(strength.rsRating),
        technical: known(ratings.technicalRating),
        setup: known(ratings.setupQualityRating),
        growth: known(ratings.growthRating),
        overall: known(ratings.overallScore),
        industryGroup: known(strength.industryGroupRank),
      })),
      trend: panel(["quarters", "years"], ({ quarters, years }) => ({
        quarterly: series(
          quarters.map((quarter) => ({
            ...period(quarter),
            grossMargin: quarter.grossmargin ?? null,
            netMargin: quarter.netmargin ?? null,
          })),
        ),
        annual: series(years.map(period)),
      })),
      valuation: panel(["valuation"], ({ valuation }) => ({
        pe: alone(known(valuation.pe)),
        ps: alone(known(valuation.ps)),
        pb: NEITHER,
        evToEbit: NEITHER,
        evToEbitda: NEITHER,
        evUsd: NOT_SERVED,
      })),
      profitability: panel(["restated"], ({ restated }) => ({
        restated: true,
        grossMargin12m: alone(known(restated.mrtGrossmargin)),
        netMargin12m: alone(known(restated.mrtNetmargin)),
        returnOnEquity: alone(known(restated.mrtRoe)),
        returnOnInvestedCapital: alone(known(restated.mrtRoic)),
      })),
      financialStrength: panel(["restated"], ({ restated }) => ({
        restated: true,
        debtToEquity: known(restated.mrqDe),
        interestCover: NOT_SERVED,
        cashUsd: NOT_SERVED,
        totalDebtUsd: NOT_SERVED,
      })),
      growth: panel(["growth"], ({ growth }) => ({
        sales: { latestQuarter: known(growth.arqRevenueGrowthYoy), year1: known(growth.aryRevenueYoyGrowth), years5PerYear: NOT_SERVED },
        eps: { latestQuarter: known(growth.arqEpsGrowthYoy), year1: known(growth.aryEpsGrowthYoy), years5PerYear: NOT_SERVED },
      })),
      ownership: panel(["ownership"], ({ ownership }) => ({
        institutions: known(ownership.instShrholders),
        changeOnQuarter: percent(ownership.instShrholdersQoqPct),
        quarterEnd: ownership.instCalendardate ?? null,
      })),
    },
  };
}
