import { formatDate } from "../../lib/format";

import type { PanelKey, Session } from "./types";

/* Every word of the stock page. A word changes on the issue first, then here. */

export const TITLES: Record<PanelKey, string> = {
  keyFacts: "Key facts",
  returns: "Returns",
  ratings: "Ratings (0 to 100)",
  trend: "Sales, earnings and margins",
  valuation: "Valuation",
  profitability: "Profitability",
  financialStrength: "Financial strength",
  growth: "Growth",
  ownership: "Ownership",
};

export const HEADER = { ticker: "Ticker", date: "Date" };
export const CHART = { expand: "Expand" };
export const COLUMNS = { stock: "Stock", industry: "Industry" };

export const KEY_FACTS = {
  marketCapUsd: "Market cap",
  averageVolume50d: "Average volume, 50 days",
  averageTrueRange14d: "Average true range, 14 days",
  high52wUsd: "52-week high",
  low52wUsd: "52-week low",
  below52wHigh: "Below 52-week high",
  average50dUsd: "50-day average",
  average200dUsd: "200-day average",
};
export const RETURNS = {
  days5: "5 days",
  month1: "1 month",
  months3: "3 months",
  months6: "6 months",
  year1: "1 year",
};
export const RATINGS = {
  relativeStrength: "Relative strength",
  technical: "Technical",
  setup: "Setup",
  growth: "Growth",
  overall: "Overall",
  industryGroup: "Industry group",
};
export const TREND = {
  annual: "Annual",
  quarterly: "Quarterly",
  sales: "Sales",
  eps: "EPS, diluted",
  margins: "Margins",
  grossMargin: "Gross margin",
  netMargin: "Net margin",
};
export const VALUATION = { pe: "P/E", ps: "P/S", pb: "P/B", evToEbit: "EV/EBIT", evToEbitda: "EV/EBITDA" };
export const PROFITABILITY = {
  grossMargin12m: "Gross margin, 12 months",
  netMargin12m: "Net margin, 12 months",
  returnOnEquity: "Return on equity",
  returnOnInvestedCapital: "Return on invested capital",
};
export const FINANCIAL_STRENGTH = {
  debtToEquity: "Liabilities to equity",
  interestCover: "Interest cover",
  cashUsd: "Cash",
  totalDebtUsd: "Total debt",
};
export const GROWTH = {
  sales: "Sales",
  eps: "EPS",
  latestQuarter: "Latest quarter",
  year1: "1 year",
  years5PerYear: "5 years, per year",
};
export const OWNERSHIP = { institutions: "Institutions holding", changeOnQuarter: "Change on the quarter before" };

/** The first figure of a panel that starts closed, in its header. */
export const FIRST_FIGURE = {
  financialStrength: "Liabilities to equity",
  growth: "Sales, 1 year",
  ownership: "Institutions",
};

export const NOT_YET_AVAILABLE = "Not yet available";
export const LOSS = "Loss";
export const RESTATED = "Restated";
/** A ratio the reader rounds to zero: the sales are there, but small beside the market value. */
export const NEAR_ZERO = "<0.1";

const noMeaning = "over the 12 months this ratio covers, so it does not show how cheap or expensive the stock is.";
export const EXPLAIN = {
  not_available: "SigmaRail cannot show this figure for any stock yet.",
  unknown: "This figure is not known for this stock on this date.",
  restated_only: "This page has only the restated figure, which may not have been known on this date.",
  negative_ev: "The company's cash is greater than its market value and debt combined, so this ratio has no useful meaning.",
  loss: `The company made a loss ${noMeaning}`,
  ebit_loss: `Earnings before interest and tax were negative ${noMeaning}`,
  ebitda_loss: `Earnings before interest, tax, depreciation and amortization were negative ${noMeaning}`,
  restated: "These figures come from the company's latest filings. They include any later changes to what it first reported.",
  average_true_range:
    "The average of the last 14 sessions' true range, as a percent of the closing price. A session's true range runs from its high to its low and includes any gap from the previous close.",
  returns: "Price change only. Dividends and spin-offs are not included.",
  names_then: "The company's name, sector, industry and exchange may not be the ones it had on this date.",
  rank_then: "This rank may use industries that some stocks didn't have on this date.",
};

/** For a company with no figures at all in the chosen view. */
export const noTrend = (view: "quarterly" | "annual", ticker: string) =>
  `SigmaRail has no ${view} figures for ${ticker} on this date.`;

/** What a panel's request was for, in "Couldn't load … ." */
export const failedPanel = (key: PanelKey, ticker: string) => {
  const what: Record<PanelKey, string> = {
    keyFacts: "key facts",
    returns: "returns",
    ratings: "ratings",
    trend: "sales, earnings and margins",
    valuation: "valuation figures",
    profitability: "profitability figures",
    financialStrength: "financial strength figures",
    growth: "growth figures",
    ownership: "ownership figures",
  };
  return `the ${what[key]} for ${ticker}`;
};
export const failedChart = (ticker: string) => `the prices for ${ticker}`;
/** The two completions of the line over the chart: "Loading … …" and "Couldn't load … ." */
export const loadingEarlier = (ticker: string) => `earlier prices for ${ticker}`;
export const failedEarlier = (ticker: string) => `the earlier prices for ${ticker}`;

export const noSuchTicker = (ticker: string) =>
  `SigmaRail has no stock with the ticker ${ticker}. Check the spelling, then try again.`;
export const noPrices = (ticker: string, date: string) =>
  `${ticker} has no prices on or before ${formatDate(date)}. Choose a later date.`;
export const sessionGap = (ticker: string, { date, gap }: Session): string | null => {
  if (!gap) return null;
  return gap.kind === "stopped"
    ? `SigmaRail has no prices for ${ticker} after ${formatDate(date)}.`
    : `SigmaRail has no prices for ${ticker} on ${formatDate(gap.asked)}. This is ${formatDate(date)}.`;
};
export const quarterEnding = (date: string) => `Quarter ending ${formatDate(date)}`;

export const periodDetail = (
  view: "quarterly" | "annual",
  period: { periodEnd: string; filed: string },
  figures: { label: string; text: string }[],
) =>
  [
    `${view === "quarterly" ? "Quarter" : "Fiscal year"} ending ${formatDate(period.periodEnd)}, filed ${formatDate(period.filed)}.`,
    ...figures.map(({ label, text }) => `${label} ${text}.`),
  ].join(" ");
