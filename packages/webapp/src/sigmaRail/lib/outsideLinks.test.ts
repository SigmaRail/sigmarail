import type { Listing } from "../api/stockSummary";

import { outsideLinks } from "./outsideLinks";

const LISTED: Listing = { isdelisted: false, companysite: null, secfilings: null };
const SITE = "http://www.apple.com";
const FILINGS = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0000320193";

const links = (ticker: string, exchange: string | null, listing: Listing | null = LISTED) =>
  outsideLinks(ticker, exchange, listing).map(({ label, href }) => [label, href]);

test("an ordinary stock has all six links, in order", () => {
  expect(links("AAPL", "NASDAQ", { isdelisted: false, companysite: SITE, secfilings: FILINGS })).toEqual([
    ["Yahoo Finance", "https://finance.yahoo.com/quote/AAPL/"],
    ["TradingView", "https://www.tradingview.com/chart/?symbol=NASDAQ%3AAAPL"],
    ["Finviz", "https://finviz.com/quote.ashx?t=AAPL"],
    ["StockAnalysis", "https://stockanalysis.com/stocks/aapl/"],
    ["Company website", SITE],
    ["SEC filings", FILINGS],
  ]);
});

test("a class share is written each site's way", () => {
  expect(links("BRK.B", "NYSE")).toEqual([
    ["Yahoo Finance", "https://finance.yahoo.com/quote/BRK-B/"],
    ["TradingView", "https://www.tradingview.com/chart/?symbol=NYSE%3ABRK.B"],
    ["Finviz", "https://finviz.com/quote.ashx?t=BRK-B"],
    ["StockAnalysis", "https://stockanalysis.com/stocks/brk.b/"],
  ]);
});

test.each([
  ["T-PC", "https://finance.yahoo.com/quote/T-PC/", "https://www.tradingview.com/chart/?symbol=NYSE%3AT%2FPC"],
  ["DCOM-P", "https://finance.yahoo.com/quote/DCOM-P/", "https://www.tradingview.com/chart/?symbol=NYSE%3ADCOM%2FP"],
])("the preferred share %s has no Finviz or StockAnalysis link", (ticker, yahoo, tradingView) => {
  expect(links(ticker, "NYSE")).toEqual([
    ["Yahoo Finance", yahoo],
    ["TradingView", tradingView],
  ]);
});

test("a fund has the four market links", () => {
  expect(links("SPY", "NYSEARCA")).toEqual([
    ["Yahoo Finance", "https://finance.yahoo.com/quote/SPY/"],
    ["TradingView", "https://www.tradingview.com/chart/?symbol=AMEX%3ASPY"],
    ["Finviz", "https://finviz.com/quote.ashx?t=SPY"],
    ["StockAnalysis", "https://stockanalysis.com/stocks/spy/"],
  ]);
});

const labels = (listing: Listing | null) => links("TWTR", "NYSE", listing).map(([label]) => label);
const MARKET = ["Yahoo Finance", "TradingView", "Finviz", "StockAnalysis"];

test("a delisted stock has only the stored addresses", () => {
  expect(links("TWTR", "NYSE", { isdelisted: true, companysite: null, secfilings: FILINGS })).toEqual([["SEC filings", FILINGS]]);
  expect(labels({ isdelisted: true, companysite: null, secfilings: null })).toEqual([]);
});

test("a stock not known to be delisted, or whose listing isn't known, keeps the market links", () => {
  expect(labels({ isdelisted: null, companysite: SITE, secfilings: null })).toEqual([...MARKET, "Company website"]);
  expect(labels(null)).toEqual(MARKET);
});

test.each(["", " ", "www.apple.com", "javascript:alert(1)", "ftp://apple.com", "data:text/html,http://apple.com"])(
  "the stored address %j is not linked",
  (address) => {
    expect(labels({ isdelisted: false, companysite: address, secfilings: address })).toEqual(MARKET);
  },
);

test("a web address is linked however its scheme is written", () => {
  expect(links("AAPL", "NASDAQ", { isdelisted: true, companysite: "HTTPS://apple.com", secfilings: null })).toEqual([["Company website", "HTTPS://apple.com"]]);
});
