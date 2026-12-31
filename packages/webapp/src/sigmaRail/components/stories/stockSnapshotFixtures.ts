import type { ChartCandlePoint } from "../../types";
import type { StockSnapshotProps } from "../stockSnapshot/StockSnapshot";
import type { Figure, KeyFacts, PanelContents, PanelData, Returns, StockAndIndustry, TrendPeriod, TrendQuarter } from "../stockSnapshot/types";

/*
 * Made-up companies for the stock page's story. The bars are drawn from a fixed seed, and the key
 * facts and returns are worked out from them, so the chart and the figures beside it agree.
 */

const known = (value: number): Figure => ({ state: "known", value });
const UNKNOWN: Figure = { state: "unknown" };
const NOT_AVAILABLE: Figure = { state: "not_available" };
const pair = (stock: number, industry: number): StockAndIndustry => ({ stock: known(stock), industry: known(industry) });
const ready = <T,>(data: T): PanelData<T> => ({ status: "ready", data });

type Panels = StockSnapshotProps["panels"];
type Page = Pick<StockSnapshotProps, "ticker" | "date" | "session" | "header" | "links" | "prices" | "panels" | "earlierDate" | "problem" | "initialTrendView" | "earlierPrices">;

/** Weekday bars up to the session, ending at the given close. */
function madeUpBars({ seed, sessions, until, close, yearChange, swing }: { seed: number; sessions: number; until: string; close: number; yearChange: number; swing: number }): ChartCandlePoint[] {
  let state = seed;
  const random = () => {
    state = (state * 48271) % 2147483647;
    return state / 2147483647 - 0.5;
  };
  const days: string[] = [];
  for (const day = new Date(`${until}T00:00:00Z`); days.length < sessions; day.setUTCDate(day.getUTCDate() - 1)) {
    if (day.getUTCDay() % 6 !== 0) days.unshift(day.toISOString().slice(0, 10));
  }
  const drift = Math.log(1 + yearChange) / 252;
  let level = 0;
  let index = 0;
  const path = days.map(() => {
    level += drift + random() * swing;
    index += 0.0004 + random() * 0.012;
    return { level, index };
  });
  const end = path[path.length - 1];
  const cents = (value: number) => Math.round(value * 100) / 100;
  const closes = path.map((point) => cents(close * Math.exp(point.level - end.level)));
  const mean = (at: number, count: number) => (at + 1 < count ? null : closes.slice(at + 1 - count, at + 1).reduce((sum, value) => sum + value, 0) / count);
  let ema = closes[0];
  return days.map((time, at) => {
    const open = at === 0 ? closes[0] : closes[at - 1] * (1 + random() * swing * 0.4);
    const high = Math.max(open, closes[at]) * (1 + Math.abs(random()) * swing * 0.6);
    const low = Math.min(open, closes[at]) * (1 - Math.abs(random()) * swing * 0.6);
    const spy = 690 * Math.exp(path[at].index - end.index);
    ema += (closes[at] - ema) * (2 / 22);
    return {
      time,
      open: cents(open),
      high: cents(high),
      low: cents(low),
      close: closes[at],
      volume: Math.round(24e6 * (1 + random() * 0.8)),
      ema21: at < 20 ? null : ema,
      sma50: mean(at, 50),
      sma200: mean(at, 200),
      rs_line: closes[at] / spy,
      spy_close: spy,
      is_future: false,
    };
  });
}

const average = (values: number[]) => values.reduce((sum, value) => sum + value, 0) / values.length;

/** A figure over more sessions than the stock has is unknown. */
function over(bars: ChartCandlePoint[], sessions: number, figure: (window: ChartCandlePoint[]) => number): Figure {
  return bars.length < sessions ? UNKNOWN : known(figure(bars.slice(-sessions)));
}

/** Of every bar after the first, which only gives its close, over the last close. */
export function averageTrueRange(bars: ChartCandlePoint[]): number {
  const ranges = bars.slice(1).map((bar, at) => Math.max(bar.high, bars[at].close) - Math.min(bar.low, bars[at].close));
  return average(ranges) / bars[bars.length - 1].close;
}

function keyFacts(bars: ChartCandlePoint[], shares: number): KeyFacts {
  const close = bars[bars.length - 1].close;
  const high = (year: ChartCandlePoint[]) => Math.max(...year.map((bar) => bar.high));
  return {
    marketCapUsd: known(close * shares),
    averageVolume50d: over(bars, 50, (window) => average(window.map((bar) => bar.volume))),
    averageTrueRange14d: over(bars, 15, averageTrueRange),
    high52wUsd: over(bars, 252, high),
    low52wUsd: over(bars, 252, (year) => Math.min(...year.map((bar) => bar.low))),
    below52wHigh: over(bars, 252, (year) => 1 - close / high(year)),
    average50dUsd: over(bars, 50, (window) => average(window.map((bar) => bar.close))),
    average200dUsd: over(bars, 200, (window) => average(window.map((bar) => bar.close))),
  };
}

function returns(bars: ChartCandlePoint[], industry: [number, number, number, number] | null): Returns {
  const change = (sessions: number) => over(bars, sessions + 1, (window) => window[sessions].close / window[0].close - 1);
  const row = (sessions: number, at: number) => ({ stock: change(sessions), industry: industry ? known(industry[at]) : NOT_AVAILABLE });
  return { days5: change(5), month1: row(21, 0), months3: row(63, 1), months6: row(126, 2), year1: row(252, 3) };
}

const quarter = (periodEnd: string, filed: string, salesUsd: number, epsUsd: number, grossMargin: number, netMargin: number): TrendQuarter => ({
  periodEnd,
  filed,
  salesUsd,
  epsUsd,
  grossMargin,
  netMargin,
});
const year = (periodEnd: string, filed: string, salesUsd: number, epsUsd: number): TrendPeriod => ({ periodEnd, filed, salesUsd, epsUsd });

const SESSION = "2026-12-18";

/* 1.2 billion shares at $214.60: $257.5B. With $41.2B of debt and $28.4B of cash, EV is $270.3B.
   Twelve months: sales $46.3B, EPS $6.80, EBIT $10.4B, EBITDA $12.4B, equity $35.0B. */
const devicesBars = madeUpBars({ seed: 77, sessions: 1300, until: SESSION, close: 214.6, yearChange: 0.22, swing: 0.034 });
const devicesQuarters = [
  quarter("2024-12-28", "2025-02-04", 11.2e9, 1.62, 0.431, 0.174),
  quarter("2025-03-29", "2025-05-06", 9.4e9, 1.28, 0.434, 0.163),
  quarter("2025-06-28", "2025-08-05", 9.1e9, 1.21, 0.437, 0.16),
  quarter("2025-09-27", "2025-11-04", 10.6e9, 1.49, 0.44, 0.169),
  quarter("2025-12-27", "2026-02-03", 12.9e9, 1.96, 0.446, 0.182),
  quarter("2026-03-28", "2026-05-05", 10.7e9, 1.53, 0.449, 0.172),
  quarter("2026-06-27", "2026-08-04", 10.4e9, 1.47, 0.451, 0.17),
  quarter("2026-09-26", "2026-11-03", 12.3e9, 1.84, 0.452, 0.18),
];
const devicesYears = [
  year("2021-09-25", "2021-11-02", 28.4e9, 3.05),
  year("2022-09-24", "2022-11-01", 31.9e9, 3.62),
  year("2023-09-30", "2023-11-07", 33.2e9, 3.9),
  year("2024-09-28", "2024-11-05", 36.5e9, 4.71),
  year("2025-09-27", "2025-11-04", 40.3e9, 5.6),
  year("2026-09-26", "2026-11-03", 46.3e9, 6.8),
];

const fullPanels: PanelContents = {
  keyFacts: keyFacts(devicesBars, 1.2e9),
  returns: returns(devicesBars, [0.012, 0.041, 0.093, 0.176]),
  ratings: { relativeStrength: known(84), technical: known(78), setup: known(61), growth: known(88), overall: known(81), industryGroup: known(73) },
  trend: { quarterly: { state: "known", periods: devicesQuarters }, annual: { state: "known", periods: devicesYears } },
  valuation: {
    pe: pair(214.6 / 6.8, 27.4),
    ps: pair(257.52 / 46.3, 4.1),
    pb: pair(257.52 / 35, 6.2),
    evToEbit: pair(270.32 / 10.4, 21.7),
    evToEbitda: pair(270.32 / 12.4, 17.9),
    evUsd: known(270.32e9),
  },
  profitability: {
    restated: true,
    grossMargin12m: pair(0.449, 0.387),
    netMargin12m: pair(8.16 / 46.3, 0.121),
    returnOnEquity: pair(8.16 / 35, 0.184),
    returnOnInvestedCapital: pair(0.178, 0.132),
  },
  financialStrength: { restated: true, debtToEquity: known(41.2 / 35), interestCover: known(8), cashUsd: known(28.4e9), totalDebtUsd: known(41.2e9) },
  growth: {
    sales: { latestQuarter: known(12.3 / 10.6 - 1), year1: known(46.3 / 40.3 - 1), years5PerYear: known((46.3 / 28.4) ** 0.2 - 1) },
    eps: { latestQuarter: known(1.84 / 1.49 - 1), year1: known(6.8 / 5.6 - 1), years5PerYear: known((6.8 / 3.05) ** 0.2 - 1) },
  },
  ownership: { institutions: known(2841), changeOnQuarter: known(0.013), quarterEnd: "2026-09-30" },
};

/** The figures no stock has a source for yet become placeholders. */
function firstBuild(panels: PanelContents): PanelContents {
  const stockOnly = ({ stock }: StockAndIndustry): StockAndIndustry => ({ stock, industry: NOT_AVAILABLE });
  const neither: StockAndIndustry = { stock: NOT_AVAILABLE, industry: NOT_AVAILABLE };
  const { returns: r, valuation: v, profitability: p, financialStrength: f, growth: g } = panels;
  return {
    ...panels,
    returns: { days5: r.days5, month1: stockOnly(r.month1), months3: stockOnly(r.months3), months6: stockOnly(r.months6), year1: stockOnly(r.year1) },
    valuation: { pe: stockOnly(v.pe), ps: stockOnly(v.ps), pb: neither, evToEbit: neither, evToEbitda: neither, evUsd: NOT_AVAILABLE },
    profitability: {
      restated: p.restated,
      grossMargin12m: stockOnly(p.grossMargin12m),
      netMargin12m: stockOnly(p.netMargin12m),
      returnOnEquity: stockOnly(p.returnOnEquity),
      returnOnInvestedCapital: stockOnly(p.returnOnInvestedCapital),
    },
    financialStrength: { ...f, interestCover: NOT_AVAILABLE, cashUsd: NOT_AVAILABLE, totalDebtUsd: NOT_AVAILABLE },
    growth: { sales: { ...g.sales, years5PerYear: NOT_AVAILABLE }, eps: { ...g.eps, years5PerYear: NOT_AVAILABLE } },
  };
}

function withStatus(panels: PanelContents): Panels {
  return Object.fromEntries(Object.entries(panels).map(([key, data]) => [key, ready(data)])) as Panels;
}

function page(company: { ticker: string; name: string; sector: string; industry: string; exchange: string }, date: string, bars: ChartCandlePoint[], panels: PanelContents): Page {
  return {
    ticker: company.ticker,
    date,
    earlierDate: false,
    session: { date: bars[bars.length - 1].time, gap: null },
    header: ready({
      company: company.name,
      sector: company.sector,
      industry: company.industry,
      exchange: company.exchange,
      priceUsd: bars[bars.length - 1].close,
    }),
    links: {
      exchange: company.exchange,
      listing: ready({ isdelisted: false, companysite: `https://www.${company.ticker.toLowerCase()}.example`, secfilings: "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany" }),
    },
    prices: ready(bars),
    panels: withStatus(panels),
  };
}

const devices = { ticker: "NGDX", name: "NORTHGATE DEVICES INC", sector: "Technology", industry: "Consumer Electronics", exchange: "NASDAQ" };

export const fullData = page(devices, SESSION, devicesBars, fullPanels);
export const firstBuildPage = page(devices, SESSION, devicesBars, firstBuild(fullPanels));

/* 1.2 billion shares at $12.57: $15.1B. With $4.4B of debt and $5.0B of cash, EV is $14.5B.
   Twelve months: sales $5.6B, net loss $3.2B, EBIT -$2.9B, EBITDA -$2.2B, equity $4.0B. */
const motorsBars = madeUpBars({ seed: 4021, sessions: 1000, until: SESSION, close: 12.57, yearChange: -0.12, swing: 0.075 });
const motorsPanels: PanelContents = {
  keyFacts: keyFacts(motorsBars, 1.2e9),
  returns: returns(motorsBars, [-0.021, 0.018, 0.034, 0.062]),
  ratings: { relativeStrength: known(31), technical: known(42), setup: known(28), growth: UNKNOWN, overall: UNKNOWN, industryGroup: known(47) },
  trend: {
    quarterly: {
      state: "known",
      periods: [
        quarter("2024-12-31", "2025-02-20", 1.73e9, -0.7, 0.098, -0.43),
        quarter("2025-03-31", "2025-05-06", 1.24e9, -0.48, 0.166, -0.44),
        quarter("2025-06-30", "2025-08-05", 1.38e9, -0.97, -0.158, -0.86),
        quarter("2025-09-30", "2025-11-04", 1.48e9, -0.96, 0.015, -0.75),
        quarter("2025-12-31", "2026-02-19", 1.29e9, -0.66, 0.093, -0.63),
        quarter("2026-03-31", "2026-05-05", 1.33e9, -0.71, 0.072, -0.64),
        quarter("2026-06-30", "2026-08-04", 1.42e9, -0.67, 0.061, -0.57),
        quarter("2026-09-30", "2026-11-05", 1.56e9, -0.62, 0.085, -0.48),
      ],
    },
    annual: {
      state: "known",
      periods: [
        year("2022-12-31", "2023-02-28", 1.66e9, -7.4),
        year("2023-12-31", "2024-02-21", 4.43e9, -5.74),
        year("2024-12-31", "2025-02-20", 4.97e9, -4.69),
        year("2025-12-31", "2026-02-19", 5.39e9, -3.07),
      ],
    },
  },
  valuation: {
    pe: pair(12.57 / -2.66, 14.2),
    ps: pair(15.08 / 5.6, 0.9),
    pb: pair(15.08 / 4, 1.8),
    evToEbit: pair(14.48 / -2.9, 12.6),
    evToEbitda: pair(14.48 / -2.2, 8.3),
    evUsd: known(14.48e9),
  },
  profitability: {
    restated: true,
    grossMargin12m: pair(0.077, 0.142),
    netMargin12m: pair(-3.2 / 5.6, 0.038),
    returnOnEquity: pair(-3.2 / 4, 0.097),
    returnOnInvestedCapital: pair(-0.345, 0.061),
  },
  financialStrength: { restated: true, debtToEquity: known(1.1), interestCover: known(-9.7), cashUsd: known(5e9), totalDebtUsd: known(4.4e9) },
  growth: {
    sales: { latestQuarter: known(1.56 / 1.48 - 1), year1: known(5.6 / 5.83 - 1), years5PerYear: UNKNOWN },
    eps: { latestQuarter: UNKNOWN, year1: UNKNOWN, years5PerYear: UNKNOWN },
  },
  ownership: { institutions: known(684), changeOnQuarter: known(-0.027), quarterEnd: "2026-09-30" },
};
const motors = { ticker: "VLTM", name: "VOLTERA MOTORS INC", sector: "Consumer Cyclical", industry: "Auto Manufacturers", exchange: "NASDAQ" };
export const lossMaking = page(motors, SESSION, motorsBars, motorsPanels);

/** The same company with $21.0B of cash: more than its market value and debt together. */
export const negativeEv = page(motors, SESSION, motorsBars, {
  ...motorsPanels,
  valuation: { ...motorsPanels.valuation, evToEbit: pair(-1.52 / -2.9, 12.6), evToEbitda: pair(-1.52 / -2.2, 8.3), evUsd: known(-1.52e9) },
  financialStrength: { ...motorsPanels.financialStrength, cashUsd: known(21e9) },
});

const labsBars = madeUpBars({ seed: 911, sessions: 108, until: SESSION, close: 38.42, yearChange: 0.5, swing: 0.06 });
const noIndustry = (stock: Figure): StockAndIndustry => ({ stock, industry: NOT_AVAILABLE });
export const shortHistory = page(
  { ticker: "HLBX", name: "HARBOR LIGHT BIOLOGICS INC", sector: "Healthcare", industry: "Biotechnology", exchange: "NYSE" },
  SESSION,
  labsBars,
  firstBuild({
    ...fullPanels,
    keyFacts: keyFacts(labsBars, 0.11e9),
    returns: returns(labsBars, null),
    ratings: { relativeStrength: UNKNOWN, technical: known(66), setup: known(58), growth: UNKNOWN, overall: UNKNOWN, industryGroup: known(69) },
    trend: {
      quarterly: {
        state: "known",
        periods: [
          quarter("2026-03-31", "2026-07-20", 84e6, 0.06, 0.612, 0.071),
          quarter("2026-06-30", "2026-08-12", 91e6, 0.08, 0.618, 0.088),
          quarter("2026-09-30", "2026-11-10", 103e6, 0.11, 0.631, 0.107),
        ],
      },
      annual: { state: "unknown" },
    },
    valuation: { pe: noIndustry(UNKNOWN), ps: noIndustry(UNKNOWN), pb: noIndustry(UNKNOWN), evToEbit: noIndustry(UNKNOWN), evToEbitda: noIndustry(UNKNOWN), evUsd: UNKNOWN },
    profitability: {
      restated: true,
      grossMargin12m: noIndustry(UNKNOWN),
      netMargin12m: noIndustry(UNKNOWN),
      returnOnEquity: noIndustry(UNKNOWN),
      returnOnInvestedCapital: noIndustry(UNKNOWN),
    },
    financialStrength: { restated: true, debtToEquity: known(0.24), interestCover: UNKNOWN, cashUsd: UNKNOWN, totalDebtUsd: UNKNOWN },
    growth: {
      sales: { latestQuarter: UNKNOWN, year1: UNKNOWN, years5PerYear: UNKNOWN },
      eps: { latestQuarter: UNKNOWN, year1: UNKNOWN, years5PerYear: UNKNOWN },
    },
    ownership: { institutions: known(96), changeOnQuarter: UNKNOWN, quarterEnd: "2026-06-30" },
  }),
);

/* On 1 Jul 2026 the quarter to March was the latest one filed. */
const EARLIER = "2026-07-01";
const earlierBars = devicesBars.filter((bar) => bar.time <= EARLIER);
const earlierPrice = earlierBars[earlierBars.length - 1].close;
export const earlierDate: Page = {
  ...page(
    devices,
    EARLIER,
    earlierBars,
    firstBuild({
      ...fullPanels,
      keyFacts: keyFacts(earlierBars, 1.2e9),
      returns: returns(earlierBars, null),
      trend: { quarterly: { state: "known", periods: devicesQuarters.slice(0, 6) }, annual: { state: "known", periods: devicesYears.slice(0, 5) } },
      // Twelve months to March 2026: sales $43.3B, EPS $6.19.
      valuation: { ...fullPanels.valuation, pe: pair(earlierPrice / 6.19, 26.1), ps: pair((earlierPrice * 1.2) / 43.3, 3.9) },
      growth: {
        sales: { latestQuarter: known(10.7 / 9.4 - 1), year1: known(40.3 / 36.5 - 1), years5PerYear: UNKNOWN },
        eps: { latestQuarter: known(1.53 / 1.28 - 1), year1: known(5.6 / 4.71 - 1), years5PerYear: UNKNOWN },
      },
    }),
  ),
  earlierDate: true,
};

/** Every figure in the panels a placeholder; the header and the chart have their data. */
function allPlaceholders(value: unknown): unknown {
  if (typeof value !== "object" || value === null) return value;
  if ("state" in value) return NOT_AVAILABLE;
  return Object.fromEntries(Object.entries(value).map(([key, inner]) => [key, allPlaceholders(inner)]));
}
export const placeholders = page(devices, SESSION, devicesBars, allPlaceholders(fullPanels) as PanelContents);

const loadingPanels = Object.fromEntries(Object.keys(fullPanels).map((key) => [key, { status: "loading" }])) as Panels;
export const loading: Page = { ...fullData, session: null, header: { status: "loading" }, links: { exchange: null, listing: { status: "loading" } }, prices: { status: "loading" }, panels: loadingPanels };

export const onePanelFailed: Page = { ...firstBuildPage, panels: { ...firstBuildPage.panels, valuation: { status: "failed", error: null } } };
export const pageFailed: Page = { ...loading, problem: { kind: "failed", error: null } };
export const noSuchTicker: Page = { ...loading, ticker: "ZZZZQ", problem: { kind: "no_such_ticker" } };
export const noPrices: Page = { ...loading, ticker: "HLBX", date: EARLIER, problem: { kind: "no_prices" } };
export const dateNotLoaded: Page = { ...firstBuildPage, date: "2026-12-22", session: { date: SESSION, gap: { kind: "not_on_date", asked: "2026-12-22" } } };

/** Opened without a date, months after the stock's last session. */
const LAST_TRADED = "2026-03-03";
const stoppedBars = motorsBars.filter((bar) => bar.time <= LAST_TRADED);
const stopped = page(motors, LAST_TRADED, stoppedBars, firstBuild({ ...motorsPanels, keyFacts: keyFacts(stoppedBars, 1.2e9), returns: returns(stoppedBars, null) }));
export const stoppedTrading: Page = { ...stopped, session: { date: LAST_TRADED, gap: { kind: "stopped" } }, earlierDate: true };

export const allLoading: Page = { ...firstBuildPage, earlierPrices: "loading" };
export const allFailed: Page = { ...firstBuildPage, earlierPrices: "failed" };

export const listingFailed: Page = { ...firstBuildPage, links: { exchange: "NASDAQ", listing: { status: "failed", error: null } } };
export const delisted: Page = {
  ...stoppedTrading,
  links: { exchange: "NASDAQ", listing: ready({ isdelisted: true, companysite: null, secfilings: "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany" }) },
};
export const preferredShare: Page = { ...firstBuildPage, ticker: "NGDX-PC" };

/** A company name of 60 characters and an industry of 40. */
export const longName = page(
  {
    ticker: "CWNPR",
    name: "CONSOLIDATED WESTERN NORTHLAND PIPELINE AND REFINING HOLDING",
    sector: "Energy",
    industry: "Oil and Gas Refining, Storage and Piping",
    exchange: "NYSE",
  },
  SESSION,
  devicesBars,
  firstBuild(fullPanels),
);
