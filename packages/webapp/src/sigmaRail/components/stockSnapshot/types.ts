/*
 * What the stock page is given. Percentages are fractions (0.242 is 24.2%), money is in dollars.
 *
 * A figure says only what is known about it. What the page shows in its place (a dash, "Loss",
 * "Not yet available") is worked out in figures.tsx, so no caller chooses the words.
 */

export type Figure =
  | { state: "known"; value: number }
  /** Unknown for this stock on this date. */
  | { state: "unknown" }
  /** SigmaRail can't show it for any stock yet. */
  | { state: "not_available" };

export type StockAndIndustry = { stock: Figure; industry: Figure };

export type PanelData<T> =
  | { status: "ready"; data: T }
  | { status: "loading" }
  | { status: "failed"; error: unknown };

export type Header = {
  company: string | null;
  sector: string | null;
  industry: string | null;
  exchange: string | null;
  priceUsd: number | null;
  /** The session the page shows, as an ISO date. */
  sessionDate: string;
  /** The chosen date, when its session isn't loaded yet and an earlier one is shown. */
  notLoadedDate: string | null;
};

export type KeyFacts = {
  marketCapUsd: Figure;
  averageVolume50d: Figure;
  averageDailyRange14d: Figure;
  high52wUsd: Figure;
  low52wUsd: Figure;
  /** How far the price is below the high: 0.05 is 5% below it. */
  below52wHigh: Figure;
  average50dUsd: Figure;
  average200dUsd: Figure;
};

export type Returns = {
  /** There is no industry return over 5 days. */
  days5: Figure;
  month1: StockAndIndustry;
  months3: StockAndIndustry;
  months6: StockAndIndustry;
  year1: StockAndIndustry;
};

export type Ratings = {
  relativeStrength: Figure;
  technical: Figure;
  setup: Figure;
  growth: Figure;
  overall: Figure;
  industryGroup: Figure;
};

/** One quarter or fiscal year. A null value is unknown for that period. */
export type TrendPeriod = {
  periodEnd: string;
  filed: string;
  salesUsd: number | null;
  epsUsd: number | null;
};
export type TrendQuarter = TrendPeriod & { grossMargin: number | null; netMargin: number | null };

/** Periods run from the oldest to the latest. */
export type TrendSeries<P> = { state: "known"; periods: P[] } | { state: "unknown" } | { state: "not_available" };
export type Trend = { quarterly: TrendSeries<TrendQuarter>; annual: TrendSeries<TrendPeriod> };

export type Valuation = {
  pe: StockAndIndustry;
  ps: StockAndIndustry;
  pb: StockAndIndustry;
  evToEbit: StockAndIndustry;
  evToEbitda: StockAndIndustry;
  /** The stock's enterprise value: without it, the sign of the two ratios above says nothing. */
  evUsd: Figure;
};

export type Profitability = {
  /** The figures are from the latest filings, so they aren't known for an earlier date. */
  restated: boolean;
  grossMargin12m: StockAndIndustry;
  netMargin12m: StockAndIndustry;
  returnOnEquity: StockAndIndustry;
  returnOnInvestedCapital: StockAndIndustry;
};

export type FinancialStrength = {
  /** The figures are from the latest filings, so they aren't known for an earlier date. */
  restated: boolean;
  debtToEquity: Figure;
  interestCover: Figure;
  cashUsd: Figure;
  totalDebtUsd: Figure;
};

export type GrowthRow = { latestQuarter: Figure; year1: Figure; years5PerYear: Figure };
export type Growth = { sales: GrowthRow; eps: GrowthRow };

export type Ownership = { institutions: Figure; changeOnQuarter: Figure };

export type PanelContents = {
  keyFacts: KeyFacts;
  returns: Returns;
  ratings: Ratings;
  trend: Trend;
  valuation: Valuation;
  profitability: Profitability;
  financialStrength: FinancialStrength;
  growth: Growth;
  ownership: Ownership;
};
export type PanelKey = keyof PanelContents;
