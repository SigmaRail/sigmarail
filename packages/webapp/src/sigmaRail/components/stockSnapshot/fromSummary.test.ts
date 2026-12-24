import type { StockSummary } from "../../api/stockSummary";

import { candles, fromSummary } from "./fromSummary";

/** Every value differs from the others, so two fields taken for each other show. */
const BAR = { date: "2026-12-21", open: 101, high: 109, low: 97, close: 105, volume: 2_000_000, sma50d: 88, sma200d: 77, ema21d: 99, spyClose: 420 };

const EMPTY: StockSummary = {
  ticker: "ABCD",
  asOfDate: "2026-12-21",
  requestedAsOfDate: null,
  latestAvailableDate: "2026-12-21",
  latestLoadedDate: "2026-12-21",
  availabilityStatus: "latest_available",
  hasEarlierBars: false,
  names: null,
  listing: null,
  price: null,
  strength: null,
  ratings: null,
  valuation: null,
  growth: null,
  restated: null,
  ownership: null,
  quarters: null,
  years: null,
  bars: null,
};
const page = (parts: Partial<StockSummary>) => fromSummary({ ...EMPTY, ...parts }, false);
const NO_PRICE = { close: null, sma50d: null, sma200d: null, high52w: null, low52w: null, avgVol50d: null, atr14Pct: null, priceVs52wHigh: null };
const UNKNOWN = { state: "unknown" };
const NOT_AVAILABLE = { state: "not_available" };

test("each of a session's prices and averages is drawn as itself, with the stock over SPY as the RS line", () => {
  expect(candles([BAR])).toEqual([
    { time: "2026-12-21", open: 101, high: 109, low: 97, close: 105, volume: 2_000_000, ema21: 99, sma50: 88, sma200: 77, rs_line: 0.25, spy_close: 420, is_future: false },
  ]);
});

test("an average or a SPY close nobody knows stays unknown, and so does the RS line", () => {
  expect(candles([{ ...BAR, sma50d: null, sma200d: null, ema21d: null, spyClose: null }])).toEqual([
    { time: "2026-12-21", open: 101, high: 109, low: 97, close: 105, volume: 2_000_000, ema21: null, sma50: null, sma200: null, rs_line: null, spy_close: null, is_future: false },
  ]);
});

test("the header says the company, its sector, industry and exchange, and the session's close", () => {
  const names = { companyName: "Abcd Corp", exchange: "NASDAQ", sector: "Technology", industry: "Semiconductors" };
  expect(page({ names, price: { ...NO_PRICE, close: 105 } }).header).toEqual({
    status: "ready",
    data: { company: "Abcd Corp", sector: "Technology", industry: "Semiconductors", exchange: "NASDAQ", priceUsd: 105 },
  });
});

test("the links have the exchange and the listing, each still there when the price or the other fails", () => {
  const names = { companyName: "Abcd Corp", exchange: "NASDAQ", sector: null, industry: null };
  const listing = { isdelisted: false, companysite: "https://abcd.example", secfilings: "https://www.sec.gov/abcd" };
  expect(page({ names, listing }).links).toEqual({ exchange: "NASDAQ", listing: { status: "ready", data: listing } });
  expect(page({ names }).links).toEqual({ exchange: "NASDAQ", listing: { status: "failed", error: null } });
  expect(page({ listing }).links).toEqual({ exchange: null, listing: { status: "ready", data: listing } });
  expect(fromSummary(undefined, true).links).toEqual({ exchange: null, listing: { status: "loading" } });
});

const QUARTER = { reportperiod: "2026-09-30", datekey: "2026-11-01", revenueusd: 1_200_000_000, epsdilUsd: 1.25, grossmargin: 0.52, netmargin: 0.13 };
const YEAR = { reportperiod: "2025-12-31", datekey: "2026-02-15", revenueusd: 4_000_000_000, epsdilUsd: 4.5 };

test("each quarter and year of the trend has its own sales, EPS, margins, end and filing date", () => {
  expect(page({ quarters: [QUARTER], years: [YEAR] }).panels.trend).toEqual({
    status: "ready",
    data: {
      quarterly: {
        state: "known",
        periods: [{ periodEnd: "2026-09-30", filed: "2026-11-01", salesUsd: 1_200_000_000, epsUsd: 1.25, grossMargin: 0.52, netMargin: 0.13 }],
      },
      annual: { state: "known", periods: [{ periodEnd: "2025-12-31", filed: "2026-02-15", salesUsd: 4_000_000_000, epsUsd: 4.5 }] },
    },
  });
});

test("a sale, EPS or margin nobody knows for a period stays unknown, never zero", () => {
  const quarters = [{ ...QUARTER, revenueusd: null, epsdilUsd: null, grossmargin: null, netmargin: null }];
  expect(page({ quarters, years: [{ ...YEAR, revenueusd: null, epsdilUsd: null }] }).panels.trend).toEqual({
    status: "ready",
    data: {
      quarterly: {
        state: "known",
        periods: [{ periodEnd: "2026-09-30", filed: "2026-11-01", salesUsd: null, epsUsd: null, grossMargin: null, netMargin: null }],
      },
      annual: { state: "known", periods: [{ periodEnd: "2025-12-31", filed: "2026-02-15", salesUsd: null, epsUsd: null }] },
    },
  });
});

test("ownership says how many institutions, their change on the quarter and the quarter's end", () => {
  const ownership = { instShrholders: 1234, instShrholdersQoqPct: 25, instCalendardate: "2026-06-30" };
  expect(page({ ownership }).panels.ownership).toEqual({
    status: "ready",
    data: { institutions: { state: "known", value: 1234 }, changeOnQuarter: { state: "known", value: 0.25 }, quarterEnd: "2026-06-30" },
  });
});

test("an ownership or valuation figure nobody knows stays unknown, never zero", () => {
  const { ownership, valuation } = page({
    ownership: { instShrholders: null, instShrholdersQoqPct: null, instCalendardate: null },
    valuation: { marketcap: null, pe: null, ps: null },
  }).panels;
  expect(ownership).toEqual({ status: "ready", data: { institutions: UNKNOWN, changeOnQuarter: UNKNOWN, quarterEnd: null } });
  const neither = { stock: NOT_AVAILABLE, industry: NOT_AVAILABLE };
  const unknown = { stock: UNKNOWN, industry: NOT_AVAILABLE };
  expect(valuation).toEqual({
    status: "ready",
    data: { pe: unknown, ps: unknown, pb: neither, evToEbit: neither, evToEbitda: neither, evUsd: NOT_AVAILABLE },
  });
});
