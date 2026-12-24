import { externalChartUrl } from "../api/screens";
import type { Listing } from "../api/stockSummary";

import { PREFERRED_SHARE } from "./externalChartSymbol";

export type OutsideLink = { label: string; href: string };

/** A stored address goes into a link only when it is a web address. */
const webAddress = (stored: string | null | undefined) => (stored && /^https?:\/\//i.test(stored.trim()) ? stored.trim() : null);

/**
 * Where to read about a stock on other sites (#1441). Each site writes a class or preferred share its
 * own way: BRK.B is BRK-B on Yahoo Finance and Finviz, and brk.b on StockAnalysis. Finviz and
 * StockAnalysis have no pages for preferred shares, and no market site has one for a delisted stock.
 * `listing` is null when it isn't known, which leaves the market sites.
 */
export function outsideLinks(ticker: string, exchange: string | null, listing: Listing | null): OutsideLink[] {
  const symbol = ticker.trim().toUpperCase();
  const dashed = encodeURIComponent(symbol.replace(/\./g, "-"));
  const listed = listing?.isdelisted !== true;
  const common = listed && !PREFERRED_SHARE.test(symbol);
  const links: { label: string; href: string | null }[] = [
    { label: "Yahoo Finance", href: listed ? `https://finance.yahoo.com/quote/${dashed}/` : null },
    { label: "TradingView", href: listed ? externalChartUrl(symbol, exchange) : null },
    { label: "Finviz", href: common ? `https://finviz.com/quote.ashx?t=${dashed}` : null },
    { label: "StockAnalysis", href: common ? `https://stockanalysis.com/stocks/${encodeURIComponent(symbol.toLowerCase())}/` : null },
    { label: "Company website", href: webAddress(listing?.companysite) },
    { label: "SEC filings", href: webAddress(listing?.secfilings) },
  ];
  return links.filter((link): link is OutsideLink => link.href !== null);
}
